"""Manual spans for the steps Phoenix cannot describe on its own."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

from opentelemetry import trace

_session_id: ContextVar[str | None] = ContextVar("copilot_session_id", default=None)

_tracer = trace.get_tracer("copilot.obs")


def trace_id_hex() -> str | None:
    """The current span's trace id, or nothing when this process is not tracing."""
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None
    return format(context.trace_id, "032x")


@contextmanager
def session_scope(session_id: str | None):
    """Tag every span in this block with the conversation, when there is one."""
    token = _session_id.set(session_id or None)
    try:
        if session_id:
            from phoenix.otel import using_attributes

            with using_attributes(session_id=session_id):
                yield
        else:
            yield
    finally:
        _session_id.reset(token)


@contextmanager
def span(name: str, **attributes):
    """Open one span and set the attributes that have a value."""
    with _tracer.start_as_current_span(name) as current:
        session_id = _session_id.get()
        if session_id and "session.id" not in attributes:
            current.set_attribute("session.id", session_id)
        for key, value in attributes.items():
            if value is None:
                continue
            current.set_attribute(key, value)
        yield current
