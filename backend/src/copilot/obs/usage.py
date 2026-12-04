"""One row per Gemini call, on a connection the request rollback cannot drop."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from threading import Lock
from typing import Any
from uuid import UUID

from opentelemetry import trace

from copilot.llm.pricing import cost_usd

log = logging.getLogger(__name__)

_writer = ThreadPoolExecutor(max_workers=2, thread_name_prefix="llm-usage")
_pending_lock = Lock()

_INSERT = """
INSERT INTO llm_usage (
    trace_id, conversation_id, document_id, node, model, kind,
    input_tokens, output_tokens, latency_ms, cost_usd
) VALUES (
    %(trace_id)s, %(conversation_id)s, %(document_id)s, %(node)s, %(model)s, %(kind)s,
    %(input_tokens)s, %(output_tokens)s, %(latency_ms)s, %(cost_usd)s
)
"""

_TOTAL = """
SELECT
    COUNT(*)::int,
    COALESCE(SUM(input_tokens), 0)::int,
    COALESCE(SUM(output_tokens), 0)::int,
    COALESCE(SUM(cost_usd), 0)
FROM llm_usage
WHERE conversation_id = %(conversation_id)s
"""

_TRACE_CALLS = """
SELECT trace_id, node, model, kind, input_tokens, output_tokens, latency_ms, cost_usd
FROM llm_usage
WHERE trace_id = ANY(%(trace_ids)s)
ORDER BY ts
"""

_EMBED_TOTALS = """
SELECT
    document_id::text,
    COALESCE(SUM(input_tokens + output_tokens), 0)::int,
    COALESCE(SUM(cost_usd), 0)
FROM llm_usage
WHERE document_id = ANY(%(document_ids)s)
GROUP BY document_id
"""


@dataclass
class _CostBox:
    value: Decimal = field(default_factory=lambda: Decimal("0"))


@dataclass
class _CallContext:
    pool: Any | None
    conversation_id: str | None
    document_id: str | None
    node: str
    cost: _CostBox
    pending: list = field(default_factory=list)
    owns_pending: bool = True


_current: ContextVar[_CallContext | None] = ContextVar("copilot_llm_call", default=None)


@contextmanager
def usage_scope(
    *,
    pool=None,
    conversation_id: str | None = None,
    document_id: str | None = None,
    node: str,
    inherit: bool = False,
):
    """Remember where the next model call belongs. Nested scopes share the turn total."""
    parent = _current.get()
    if inherit and parent is None:
        yield
        return
    if inherit and parent is not None:
        context = _CallContext(
            pool=parent.pool,
            conversation_id=parent.conversation_id,
            document_id=document_id if document_id is not None else parent.document_id,
            node=node,
            cost=parent.cost,
            pending=parent.pending,
            owns_pending=False,
        )
    else:
        context = _CallContext(
            pool=pool,
            conversation_id=conversation_id,
            document_id=document_id,
            node=node,
            cost=_CostBox(),
        )
    token = _current.set(context)
    try:
        yield context
    finally:
        if context.owns_pending:
            _drain(context.pending)
        _current.reset(token)


def scope_cost() -> Decimal | None:
    context = _current.get()
    if context is None:
        return None
    return context.cost.value


def record_model_call(
    *,
    kind: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: int,
    settings,
    defer: bool = False,
) -> Decimal:
    """Price the call, add it to the turn, and insert a row when a pool is in scope.

    ``defer`` writes the row on a side thread so the next retrieval step does not
    wait on Postgres. The usage scope flushes those rows before it ends.
    """
    cost = cost_usd(
        model,
        kind=kind,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        settings=settings,
    )
    _stamp_span(cost)
    context = _current.get()
    if context is None:
        return cost
    context.cost.value += cost
    if context.pool is None:
        return cost
    if defer:
        _schedule(
            context,
            kind=kind,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            cost=cost,
        )
        return cost
    try:
        _insert(context, kind=kind, model=model, input_tokens=input_tokens, output_tokens=output_tokens, latency_ms=latency_ms, cost=cost)
    except Exception:
        log.exception("llm usage was not saved")
    return cost


def calls_for_traces(conn, trace_ids: list[str]) -> dict[str, list[dict]]:
    """Model calls already stored for these traces, oldest first."""
    ids = [item for item in trace_ids if item]
    if not ids:
        return {}
    with conn.transaction():
        rows = conn.execute(_TRACE_CALLS, {"trace_ids": ids}).fetchall()
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row[0], []).append(_call_view(row))
    return grouped


def embed_totals(conn, document_ids: list[str]) -> dict[str, dict]:
    """Embedding tokens and list-price cost already stored for these uploads."""
    ids = [parsed for item in document_ids if (parsed := _uuid_or_none(item))]
    if not ids:
        return {}
    with conn.transaction():
        rows = conn.execute(_EMBED_TOTALS, {"document_ids": ids}).fetchall()
    return {
        row[0]: {
            "embed_tokens": int(row[1]),
            "embed_cost_usd": float(Decimal(row[2]).quantize(Decimal("0.000001"))),
        }
        for row in rows
    }


def conversation_usage(conn, conversation_id: str) -> dict:
    """Tokens and USD already stored for this conversation."""
    with conn.transaction():
        row = conn.execute(_TOTAL, {"conversation_id": conversation_id}).fetchone()
    calls, input_tokens, output_tokens, cost = row
    return {
        "calls": int(calls),
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "cost_usd": float(Decimal(cost).quantize(Decimal("0.000001"))),
    }


def _call_view(row) -> dict:
    return {
        "node": row[1],
        "model": row[2],
        "kind": row[3],
        "input_tokens": int(row[4]),
        "output_tokens": int(row[5]),
        "latency_ms": int(row[6]),
        "cost_usd": float(Decimal(row[7]).quantize(Decimal("0.000001"))),
    }


def _stamp_span(cost: Decimal) -> None:
    current = trace.get_current_span()
    if not current.is_recording():
        return
    current.set_attribute("cost_usd", float(cost))


def _schedule(
    context: _CallContext,
    *,
    kind: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: int,
    cost: Decimal,
) -> None:
    from copilot.obs.spans import trace_id_hex

    trace_id = trace_id_hex()
    future = _writer.submit(
        _insert,
        context,
        kind=kind,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        cost=cost,
        trace_id=trace_id,
    )
    with _pending_lock:
        context.pending.append(future)


def _drain(pending: list) -> None:
    with _pending_lock:
        futures = list(pending)
        pending.clear()
    for future in futures:
        try:
            future.result()
        except Exception:
            log.exception("llm usage was not saved")


def _insert(
    context: _CallContext,
    *,
    kind: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: int,
    cost: Decimal,
    trace_id: str | None = None,
) -> None:
    if trace_id is None:
        from copilot.obs.spans import trace_id_hex

        trace_id = trace_id_hex()

    with context.pool.connection() as conn:
        with conn.transaction():
            conn.execute(
                _INSERT,
                {
                    "trace_id": trace_id,
                    "conversation_id": context.conversation_id,
                    "document_id": _uuid_or_none(context.document_id),
                    "node": context.node,
                    "model": model or "unknown",
                    "kind": kind,
                    "input_tokens": max(int(input_tokens), 0),
                    "output_tokens": max(int(output_tokens), 0),
                    "latency_ms": max(int(latency_ms), 0),
                    "cost_usd": cost,
                },
            )


def _uuid_or_none(value: str | None):
    if not value:
        return None
    try:
        return UUID(str(value))
    except ValueError:
        return None
