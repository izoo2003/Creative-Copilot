"""Key cursor: model ladder, key advancement, wrap to key 1, no key material in logs."""

from __future__ import annotations

import logging
import threading

import pytest

from copilot.llm.client import classify_gemini_error
from copilot.llm.pool import AllKeysRateLimited, KeyPool, QuotaExceeded, TransientFailure

KEYS = (
    "super-secret-key-one",
    "super-secret-key-two",
    "super-secret-key-three",
)
MODELS = ("gemini-base", "gemini-fallback-1", "gemini-fallback-2")
EMBEDDING_MODEL = "gemini-embedding-test"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_pool(clock: Clock | None = None, **kwargs: object) -> KeyPool:
    clock = clock or Clock()
    return KeyPool(
        keys=list(KEYS),
        chat_models=list(MODELS),
        embedding_model=EMBEDDING_MODEL,
        clock=clock.time,
        sleeper=clock.sleep,
        transient_backoff_s=kwargs.pop("transient_backoff_s", 0.0),  # type: ignore[arg-type]
        **kwargs,  # type: ignore[arg-type]
    )


def test_success_stays_on_key_1_and_the_base_model() -> None:
    pool = make_pool()
    seen: list[tuple[str, str]] = []

    def call(api_key: str, model: str) -> str:
        seen.append((api_key, model))
        return "ok"

    first = pool.chat(call)
    second = pool.chat(call)

    assert first.key_index == 1
    assert second.key_index == 1
    assert first.model == MODELS[0]
    assert second.model == MODELS[0]
    assert seen == [(KEYS[0], MODELS[0]), (KEYS[0], MODELS[0])]


def test_exhausted_key_moves_to_the_next_key_and_stays_there() -> None:
    pool = make_pool()
    seen: list[str] = []

    def call(api_key: str, model: str) -> str:
        seen.append(api_key)
        if api_key == KEYS[0]:
            raise QuotaExceeded(retry_after=30)
        return "ok"

    first = pool.chat(call)
    second = pool.chat(call)

    assert first.key_index == 2
    assert first.model == MODELS[0]
    assert second.key_index == 2
    assert seen == [KEYS[0], KEYS[0], KEYS[0], KEYS[1], KEYS[1]]


def test_full_cycle_waits_for_cooldown_then_tries_key_1(caplog: pytest.LogCaptureFixture) -> None:
    clock = Clock()
    pool = make_pool(clock)
    seen: list[tuple[str, str]] = []

    def call(api_key: str, model: str) -> str:
        seen.append((api_key, model))
        if len(seen) <= 9:
            raise QuotaExceeded(retry_after=45)
        return "recovered"

    with caplog.at_level(logging.INFO, logger="copilot.llm.pool"):
        result = pool.chat(call)

    assert result.value == "recovered"
    assert result.key_index == 1
    assert result.model == MODELS[0]
    assert clock.sleeps == [45.0]
    assert seen[0] == (KEYS[0], MODELS[0])
    assert seen[3] == (KEYS[1], MODELS[0])
    assert seen[6] == (KEYS[2], MODELS[0])
    assert seen[9] == (KEYS[0], MODELS[0])
    assert "key=1" in caplog.text
    assert "model=gemini-base" in caplog.text


def test_when_the_retry_also_fails_the_error_names_no_key() -> None:
    clock = Clock()
    pool = make_pool(clock)

    def call(api_key: str, model: str) -> str:
        raise QuotaExceeded()

    with pytest.raises(AllKeysRateLimited, match="all keys are rate limited") as caught:
        pool.chat(call)

    assert clock.sleeps == [60.0]
    message = str(caught.value)
    for secret in KEYS:
        assert secret not in message


def test_key_strings_never_appear_in_logs_or_result(caplog: pytest.LogCaptureFixture) -> None:
    pool = make_pool()

    def call(api_key: str, model: str) -> str:
        if api_key == KEYS[0]:
            raise QuotaExceeded(retry_after=12)
        return "ok"

    with caplog.at_level(logging.DEBUG, logger="copilot.llm.pool"):
        result = pool.chat(call)

    blob = f"{result!r}\n{caplog.text}"
    for secret in KEYS:
        assert secret not in blob
    assert result.key_index == 2
    assert set(result.__dataclass_fields__) == {"value", "key_index", "model"}


def test_embed_uses_one_model_and_the_same_key_cursor() -> None:
    pool = make_pool()
    embed_models: list[str] = []

    def embed(api_key: str, model: str) -> list[float]:
        embed_models.append(model)
        if api_key == KEYS[0]:
            raise QuotaExceeded()
        return [0.1]

    embedded = pool.embed(embed)

    assert embed_models == [EMBEDDING_MODEL, EMBEDDING_MODEL]
    assert embedded.key_index == 2
    assert embedded.model == EMBEDDING_MODEL
    assert MODELS[0] not in embed_models

    def chat(api_key: str, model: str) -> str:
        assert api_key == KEYS[1]
        assert model == MODELS[0]
        return "ok"

    assert pool.chat(chat).key_index == 2


def test_two_transient_retries_then_the_same_model_can_succeed() -> None:
    clock = Clock()
    pool = make_pool(clock, transient_backoff_s=0.2)
    attempts = {"n": 0}

    def call(api_key: str, model: str) -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise TransientFailure()
        return "ok"

    result = pool.chat(call)

    assert result.key_index == 1
    assert result.model == MODELS[0]
    assert attempts["n"] == 3
    assert clock.sleeps == [0.2, 0.2]


def test_repeated_transient_failure_moves_to_the_fallback_model() -> None:
    pool = make_pool()
    seen: list[str] = []

    def call(api_key: str, model: str) -> str:
        seen.append(model)
        if model == MODELS[0]:
            raise TransientFailure()
        return "ok"

    result = pool.chat(call)

    assert result.key_index == 1
    assert result.model == MODELS[1]
    assert seen == [MODELS[0], MODELS[0], MODELS[0], MODELS[1]]


def test_a_provider_call_does_not_block_another_call() -> None:
    pool = make_pool()
    entered = threading.Semaphore(0)
    release = threading.Event()
    errors: list[BaseException] = []

    def call(api_key: str, model: str) -> str:
        entered.release()
        if not release.wait(timeout=2):
            raise TimeoutError("the other call never started")
        return "ok"

    def run() -> None:
        try:
            pool.chat(call)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    try:
        assert entered.acquire(timeout=1)
        assert entered.acquire(timeout=1)
    finally:
        release.set()
    for thread in threads:
        thread.join(timeout=2)
        assert not thread.is_alive()
    assert errors == []


def test_the_sdk_waits_longer_than_five_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, int] = {}

    class FakeClient:
        def __init__(self, *, api_key: str | None = None, http_options=None) -> None:
            captured["timeout"] = http_options.timeout

    import google.genai as genai

    from copilot.llm.client import GeminiClient

    monkeypatch.setattr(genai, "Client", FakeClient)
    GeminiClient(pool=make_pool())._sdk("key-a")

    assert captured["timeout"] >= 10_000


def test_classify_quota_transient_and_retry_delay() -> None:
    class RateLimited(Exception):
        code = 429
        retry_after = 12

    class ServerDown(Exception):
        status_code = 503

    class Exhausted(Exception):
        def __str__(self) -> str:
            return "RESOURCE_EXHAUSTED retryDelay 7s"

    class TimedOut(TimeoutError):
        pass

    class BadRequest(Exception):
        code = 400

    quota = classify_gemini_error(RateLimited())
    assert isinstance(quota, QuotaExceeded)
    assert quota is not None and quota.retry_after == 12

    assert isinstance(classify_gemini_error(ServerDown()), TransientFailure)

    from_status = classify_gemini_error(Exhausted())
    assert isinstance(from_status, QuotaExceeded)
    assert from_status is not None and from_status.retry_after == 7

    assert isinstance(classify_gemini_error(TimedOut()), TransientFailure)
    assert classify_gemini_error(BadRequest("nope")) is None
