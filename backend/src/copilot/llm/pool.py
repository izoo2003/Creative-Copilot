"""Key and model cursor for Gemini calls.

A call stays on the current key and tries the base model, then each fallback.
Quota or a repeated transient failure cools that pair down and tries the next
model. When every model on the key fails, the next call starts on the next key.
After the last key, the cursor returns to key 1.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")
Caller = Callable[[str, str], T]

DEFAULT_COOLDOWN_S = 60.0
DEFAULT_TRANSIENT_RETRIES = 2
DEFAULT_TRANSIENT_BACKOFF_S = 0.25


class QuotaExceeded(Exception):
    """The provider rejected this key and model for quota or rate limit."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("gemini quota exhausted")
        self.retry_after = retry_after


class TransientFailure(Exception):
    """A timeout or 5xx response that may succeed on a short retry."""

    def __init__(self) -> None:
        super().__init__("gemini transient error")


class AllKeysRateLimited(RuntimeError):
    """Every key's models were cooling down, including a last try of key 1."""

    def __init__(self) -> None:
        super().__init__("all keys are rate limited")


@dataclass(slots=True)
class PoolResult:
    value: Any
    key_index: int
    model: str


class KeyPool:
    """In-memory cursor shared by chat and embed calls."""

    def __init__(
        self,
        keys: list[str],
        chat_models: list[str],
        embedding_model: str,
        *,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
        default_cooldown_s: float = DEFAULT_COOLDOWN_S,
        transient_retries: int = DEFAULT_TRANSIENT_RETRIES,
        transient_backoff_s: float = DEFAULT_TRANSIENT_BACKOFF_S,
    ) -> None:
        if len(keys) < 1:
            raise ValueError("at least one API key is required")
        if len(chat_models) < 1:
            raise ValueError("at least one chat model is required")
        if not embedding_model.strip():
            raise ValueError("embedding model is required")
        self._keys = keys
        self._chat_models = list(chat_models)
        self._embedding_model = embedding_model
        self._clock = clock or time.monotonic
        self._sleeper = sleeper or time.sleep
        self._default_cooldown_s = default_cooldown_s
        self._transient_retries = transient_retries
        self._transient_backoff_s = transient_backoff_s
        self._cursor = 0
        self._cooldowns: dict[tuple[int, str], float] = {}
        self._lock = Lock()

    def chat(self, call: Caller[T]) -> PoolResult:
        return self._run(self._chat_models, call)

    def embed(self, call: Caller[T]) -> PoolResult:
        return self._run([self._embedding_model], call)

    def _run(self, models: list[str], call: Caller[Any]) -> PoolResult:
        with self._lock:
            start = self._cursor
            for step in range(len(self._keys)):
                key_index = (start + step) % len(self._keys)
                result = self._try_key(key_index, models, call)
                if result is not None:
                    self._cursor = key_index
                    self._log_served(result)
                    return result
                self._log_key_exhausted(key_index)
            self._cursor = 0
            self._wait_until_key_has_a_model(0, models)
            result = self._try_key(0, models, call)
            if result is not None:
                self._cursor = 0
                self._log_served(result)
                return result
            raise AllKeysRateLimited()

    def _try_key(self, key_index: int, models: list[str], call: Caller[Any]) -> PoolResult | None:
        for model in models:
            if self._cooling(key_index, model):
                continue
            result = self._attempt(key_index, model, call)
            if result is not None:
                return result
        return None

    def _attempt(self, key_index: int, model: str, call: Caller[Any]) -> PoolResult | None:
        transient_failures = 0
        while True:
            try:
                value = self._without_lock(lambda: call(self._keys[key_index], model))
            except QuotaExceeded as exc:
                self._cool(key_index, model, exc.retry_after)
                self._log_cooldown(key_index, model, exc.retry_after)
                return None
            except TransientFailure:
                if transient_failures >= self._transient_retries:
                    self._cool(key_index, model, None)
                    self._log_cooldown(key_index, model, None)
                    return None
                transient_failures += 1
                self._without_lock(lambda: self._sleeper(self._transient_backoff_s))
                continue
            return PoolResult(value=value, key_index=key_index + 1, model=model)

    def _cooling(self, key_index: int, model: str) -> bool:
        until = self._cooldowns.get((key_index, model))
        return until is not None and until > self._clock()

    def _cool(self, key_index: int, model: str, retry_after: float | None) -> None:
        delay = retry_after if retry_after is not None and retry_after > 0 else self._default_cooldown_s
        self._cooldowns[(key_index, model)] = self._clock() + delay

    def _wait_until_key_has_a_model(self, key_index: int, models: list[str]) -> None:
        now = self._clock()
        pending = [
            until
            for model in models
            if (until := self._cooldowns.get((key_index, model))) is not None and until > now
        ]
        if len(pending) < len(models):
            return
        delay = min(pending) - now
        if delay > 0:
            self._without_lock(lambda: self._sleeper(delay))

    def _without_lock(self, fn: Callable[[], Any]) -> Any:
        """The cursor lock must not cover the provider call or a cooldown sleep.

        Chat and retrieval share this pool. Holding the lock for a generation
        makes the embedding call look as slow as that generation.
        """
        self._lock.release()
        try:
            return fn()
        finally:
            self._lock.acquire()

    def _log_served(self, result: PoolResult) -> None:
        logger.info("gemini call served key=%s model=%s", result.key_index, result.model)

    def _log_key_exhausted(self, key_index: int) -> None:
        nxt = (key_index + 1) % len(self._keys) + 1
        logger.info("gemini key %s exhausted its models; next key is %s", key_index + 1, nxt)

    def _log_cooldown(self, key_index: int, model: str, retry_after: float | None) -> None:
        delay = retry_after if retry_after is not None and retry_after > 0 else self._default_cooldown_s
        logger.info(
            "gemini key %s model %s cooling down for %ss",
            key_index + 1,
            model,
            delay,
        )
