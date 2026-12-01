"""Drop secrets before a span is exported."""

from __future__ import annotations

import re
from collections.abc import Mapping

from opentelemetry.sdk.trace import SpanProcessor

_SECRET = re.compile(r"AQ\.[A-Za-z0-9_\-]+|AIza[0-9A-Za-z0-9_\-]+")
_DROP_KEY = re.compile(
    r"api[_-]?key|authorization|password|secret|database_url|conninfo",
    re.IGNORECASE,
)


def redact_text(value: str) -> str:
    return _SECRET.sub("[redacted]", value)


def redact_attributes(attributes: Mapping) -> dict:
    """A copy with secret-looking keys and values removed."""
    cleaned: dict = {}
    for key, value in attributes.items():
        if _DROP_KEY.search(str(key)):
            cleaned[str(key)] = "[redacted]"
            continue
        cleaned[str(key)] = _redact_value(value)
    return cleaned


class RedactingProcessor(SpanProcessor):
    """Runs before the exporter copies the span out."""

    def _on_ending(self, span) -> None:
        _redact_mapping(getattr(span, "_attributes", None))
        for event in getattr(span, "_events", ()) or ():
            _redact_mapping(getattr(event, "_attributes", None))


def _redact_value(value):
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, tuple):
        return tuple(_redact_value(item) if isinstance(item, str) else item for item in value)
    if isinstance(value, list):
        return [_redact_value(item) if isinstance(item, str) else item for item in value]
    return value


def _redact_mapping(mapping) -> None:
    if mapping is None or not hasattr(mapping, "keys"):
        return
    locked = getattr(mapping, "_immutable", False) is True
    if locked:
        mapping._immutable = False
    try:
        for key in list(mapping.keys()):
            if _DROP_KEY.search(str(key)):
                mapping[key] = "[redacted]"
                continue
            value = mapping[key]
            replacement = _redact_value(value)
            if replacement != value:
                mapping[key] = replacement
    finally:
        if locked:
            mapping._immutable = True
