"""The only module that calls the Gemini SDK."""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any

from copilot.llm.pool import KeyPool, PoolResult, QuotaExceeded, TransientFailure

log = logging.getLogger(__name__)

# A stuck socket used to wait with no limit. 60 seconds is enough for a
# minimal-thinking reply and still ends a call that will not finish.
_DEFAULT_TIMEOUT_MS = 60_000

_QUOTA_CODES = {429}
_TRANSIENT_CODES = {408, 500, 502, 503, 504}
_RETRY_DELAY = re.compile(r"(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


def classify_gemini_error(exc: BaseException) -> QuotaExceeded | TransientFailure | None:
    """Map a provider exception onto the pool's two failure types."""
    if isinstance(exc, (QuotaExceeded, TransientFailure)):
        return exc
    code = _status_code(exc)
    if code in _QUOTA_CODES:
        return QuotaExceeded(retry_after=_retry_after(exc))
    if code in _TRANSIENT_CODES:
        return TransientFailure()
    if _looks_like_quota(exc):
        return QuotaExceeded(retry_after=_retry_after(exc))
    if _looks_like_timeout(exc):
        return TransientFailure()
    return None


class GeminiClient:
    def __init__(self, settings: Any | None = None, pool: KeyPool | None = None) -> None:
        if pool is not None and settings is None:
            self._settings = None
            self._pool = pool
            self._sdk_clients: dict[int, Any] = {}
            return
        if settings is None:
            from copilot.config import get_settings

            settings = get_settings()
        self._settings = settings
        self._pool = pool or KeyPool(
            keys=settings.api_keys(),
            chat_models=settings.chat_models(),
            embedding_model=settings.embedding_model,
        )
        self._sdk_clients: dict[int, Any] = {}

    def generate(
        self,
        contents: Any,
        *,
        system_instruction: str | None = None,
        tools: Any = None,
        temperature: float | None = None,
    ) -> PoolResult:
        def attempt(api_key: str, model: str) -> Any:
            return self._invoke(
                api_key,
                lambda sdk: sdk.models.generate_content(
                    model=model,
                    contents=contents,
                    config=self._generate_config(
                        system_instruction=system_instruction,
                        tools=tools,
                        temperature=temperature,
                    ),
                ),
            )

        return self._recorded("chat", lambda: self._pool.chat(attempt))

    def embed(self, texts: list[str], *, task_type: str | None = None) -> PoolResult:
        def attempt(api_key: str, model: str) -> Any:
            return self._invoke(
                api_key,
                lambda sdk: sdk.models.embed_content(
                    model=model,
                    contents=texts,
                    config=self._embed_config(task_type),
                ),
            )

        return self._recorded("embed", lambda: self._pool.embed(attempt))

    def _recorded(self, kind: str, call) -> PoolResult:
        started = time.perf_counter()
        result = call()
        try:
            from copilot.obs.usage import record_model_call

            input_tokens, output_tokens = _usage_tokens(result.value)
            record_model_call(
                kind=kind,
                model=result.model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=int((time.perf_counter() - started) * 1000),
                settings=self._settings,
                defer=True,
            )
        except Exception:
            log.exception("llm usage was not saved")
        return result

    def _invoke(self, api_key: str, send: Any) -> Any:
        try:
            return send(self._sdk(api_key))
        except (QuotaExceeded, TransientFailure):
            raise
        except Exception as exc:
            classified = classify_gemini_error(exc)
            if classified is None:
                raise
            raise classified from exc

    def _sdk(self, api_key: str) -> Any:
        slot = _key_slot(api_key, self._pool_keys())
        client = self._sdk_clients.get(slot)
        if client is None:
            from google import genai
            from google.genai import types

            client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=self._timeout_ms()),
            )
            self._sdk_clients[slot] = client
        return client

    def warm(self) -> None:
        """Open the HTTP connection before the first user message."""

        def run() -> None:
            try:
                self.embed(["."], task_type="RETRIEVAL_QUERY")
            except Exception:
                log.info("gemini connection warmup did not finish")

        threading.Thread(target=run, name="gemini-warmup", daemon=True).start()

    def _timeout_ms(self) -> int:
        if self._settings is None:
            return _DEFAULT_TIMEOUT_MS
        return int(self._settings.llm_timeout_s * 1000)

    def _pool_keys(self) -> list[str]:
        if self._settings is None:
            return []
        return self._settings.api_keys()

    def _generate_config(
        self,
        *,
        system_instruction: str | None,
        tools: Any,
        temperature: float | None,
    ) -> Any:
        from google.genai import types

        kwargs: dict[str, Any] = {
            "temperature": self._temperature(temperature),
            "max_output_tokens": self._max_output_tokens(),
        }
        if system_instruction is not None:
            kwargs["system_instruction"] = system_instruction
        if tools is not None:
            kwargs["tools"] = tools
        thinking = _thinking_config(types, self._thinking_level())
        if thinking is not None:
            kwargs["thinking_config"] = thinking
        automatic = getattr(types, "AutomaticFunctionCallingConfig", None)
        if automatic is not None:
            kwargs["automatic_function_calling"] = automatic(disable=True)
        return types.GenerateContentConfig(**kwargs)

    def _embed_config(self, task_type: str | None = None) -> Any:
        from google.genai import types

        dim = 768 if self._settings is None else self._settings.embedding_dim
        if task_type is None:
            return types.EmbedContentConfig(output_dimensionality=dim)
        return types.EmbedContentConfig(output_dimensionality=dim, task_type=task_type)

    def _max_output_tokens(self) -> int:
        if self._settings is None:
            return 2048
        return self._settings.llm_max_output_tokens

    def _temperature(self, override: float | None) -> float:
        if override is not None:
            return override
        if self._settings is None:
            return 0.1
        return self._settings.llm_temperature

    def _thinking_level(self) -> str:
        if self._settings is None:
            return "LOW"
        return self._settings.llm_thinking_level


def _usage_tokens(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage_metadata", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage_metadata")

    def one(name: str) -> int:
        if usage is None:
            return 0
        value = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return 0
        return int(value)

    return one("prompt_token_count"), one("candidates_token_count")


def _key_slot(api_key: str, keys: list[str]) -> int:
    try:
        return keys.index(api_key)
    except ValueError:
        return hash(api_key)


def _thinking_config(types_module: Any, level: str) -> Any | None:
    config_cls = getattr(types_module, "ThinkingConfig", None)
    if config_cls is None:
        return None
    level_enum = getattr(types_module, "ThinkingLevel", None)
    resolved: Any = level
    if level_enum is not None:
        resolved = getattr(level_enum, level.upper(), level)
    try:
        return config_cls(thinking_level=resolved)
    except TypeError:
        return None


def _status_code(exc: BaseException) -> int | None:
    for name in ("code", "status_code", "status"):
        value = getattr(exc, name, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        return status
    return None


def _looks_like_quota(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".upper()
    return "RESOURCE_EXHAUSTED" in text or "QUOTA" in text


def _looks_like_timeout(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    text = f"{type(exc).__name__} {exc}".upper()
    return "TIMEOUT" in text or "DEADLINE_EXCEEDED" in text or "UNAVAILABLE" in text


def _retry_after(exc: BaseException) -> float | None:
    direct = _coerce_delay(getattr(exc, "retry_after", None))
    if direct is not None:
        return direct
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None:
        header = _coerce_delay(headers.get("retry-after") if hasattr(headers, "get") else None)
        if header is not None:
            return header
    details = getattr(exc, "details", None)
    if isinstance(details, dict):
        parsed = _coerce_delay(details.get("retryDelay") or details.get("retry_delay"))
        if parsed is not None:
            return parsed
    match = _RETRY_DELAY.search(str(exc))
    if match is not None:
        return _coerce_delay(match.group(0))
    return None


def _coerce_delay(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    if isinstance(value, str):
        match = _RETRY_DELAY.search(value) or re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", value)
        if match is None:
            return None
        number = float(match.group(1))
        return number if number > 0 else None
    return None
