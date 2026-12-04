"""Spans, list-price cost, and the conversation total."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager, nullcontext
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import MemorySaver
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from copilot.agent.graph import compile_graph, run_turn
from copilot.llm.pool import PoolResult
from copilot.llm.pricing import cost_usd
from copilot.obs.redact import RedactingProcessor, redact_attributes
from copilot.obs.tracing import set_tracing_enabled
from copilot.obs.usage import conversation_usage, record_model_call, usage_scope

_exporter = InMemorySpanExporter()
_provider: TracerProvider | None = None


@pytest.fixture
def recorded():
    _install_provider()
    _exporter.clear()
    set_tracing_enabled(True)
    yield _exporter
    set_tracing_enabled(False)
    _exporter.clear()


def test_list_price_uses_the_model_table() -> None:
    cost = cost_usd(
        "gemini-3.5-flash-lite",
        kind="chat",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        settings=None,
    )

    assert cost == Decimal("2.800000")


def test_an_unknown_embedding_uses_the_embed_rate() -> None:
    settings = SimpleNamespace(price_input_per_m=1, price_output_per_m=2, price_embed_per_m=3)

    cost = cost_usd(
        "other-embed",
        kind="embed",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        settings=settings,
    )

    assert cost == Decimal("3.000000")


def test_secret_attributes_are_removed() -> None:
    cleaned = redact_attributes(
        {
            "input.value": "token AQ.super-secret-key and AIzaSyABC123",
            "gen_ai.request.api_key": "AQ.super-secret-key",
        }
    )

    assert "AQ.super-secret-key" not in str(cleaned)
    assert "AIzaSyABC123" not in str(cleaned)
    assert cleaned["gen_ai.request.api_key"] == "[redacted]"


def test_a_finished_span_drops_the_api_key(recorded) -> None:
    tracer = trace.get_tracer("copilot.test")
    with tracer.start_as_current_span("secret") as current:
        current.set_attribute("input.value", "token AQ.super-secret-key")
        current.set_attribute("authorization", "Bearer AQ.super-secret-key")

    span = recorded.get_finished_spans()[-1]
    assert "AQ.super-secret-key" not in str(dict(span.attributes))
    assert span.attributes["authorization"] == "[redacted]"


def test_a_chat_span_keeps_the_conversation(monkeypatch, recorded) -> None:
    monkeypatch.setattr("copilot.agent.graph.list_ready_documents", lambda conn, user_id: [])
    graph = compile_graph(MemorySaver())
    result = run_turn(
        graph,
        object(),
        _Client("Total 999."),
        SimpleNamespace(agent_max_tool_rounds=5),
        "thread-9",
        "Hello",
        "demo",
    )

    chat = _named(recorded, "chat.turn")
    verify = _named(recorded, "verify")
    names = {item.name for item in recorded.get_finished_spans()}
    assert {"chat.turn", "load_context", "agent", "verify"} <= names
    assert chat.attributes["session.id"] == "thread-9"
    assert result["trace_id"] == format(chat.context.trace_id, "032x")
    assert "999" in verify.attributes["verify.unmatched_numbers"]
    assert result["usage"]["cost_usd"] is None


def test_a_priced_call_is_the_turn_cost(monkeypatch) -> None:
    monkeypatch.setattr("copilot.agent.graph.list_ready_documents", lambda conn, user_id: [])
    pool = _Pool()
    graph = compile_graph(MemorySaver())
    result = run_turn(
        graph,
        object(),
        _PricedClient(),
        SimpleNamespace(agent_max_tool_rounds=5),
        "thread-cost",
        "Hello",
        "demo",
        pool=pool,
    )

    assert pool.params[0]["cost_usd"] == Decimal("5.300000")
    assert pool.params[0]["node"] == "agent"
    assert pool.params[0]["conversation_id"] == "thread-cost"
    assert result["usage"]["cost_usd"] == pytest.approx(5.3)


def test_an_upload_span_names_the_document(monkeypatch, recorded) -> None:
    from copilot.ingestion.pipeline import process_job
    from copilot.jobs.queue import Job, StoredFile

    document_id = uuid4()
    job = Job(id=uuid4(), document_id=document_id, attempts=1, max_attempts=3)
    monkeypatch.setattr(
        "copilot.ingestion.pipeline._conversation_id",
        lambda conn, document_id: "conv-9",
    )
    monkeypatch.setattr(
        "copilot.ingestion.pipeline.load_file",
        lambda conn, document_id: StoredFile(id=document_id, kind="text", content=b"Write in a calm voice.\n"),
    )
    monkeypatch.setattr("copilot.ingestion.pipeline.mark_stage", lambda *args, **kwargs: None)
    monkeypatch.setattr("copilot.ingestion.pipeline.embed_texts", lambda *args, **kwargs: [[0.0]])
    monkeypatch.setattr("copilot.ingestion.pipeline.store_ready", lambda *args, **kwargs: None)

    process_job(
        object(),
        object(),
        job,
        SimpleNamespace(
            chunk_target_tokens=350,
            chunk_overlap_tokens=50,
            embed_batch_size=32,
            embedding_dim=1,
        ),
    )

    upload = _named(recorded, "upload")
    names = {item.name for item in recorded.get_finished_spans()}
    assert upload.attributes["document.id"] == str(document_id)
    assert upload.attributes["session.id"] == "conv-9"
    assert {"parse", "chunk", "embed", "store"} <= names


def test_search_records_the_score_and_abstention(monkeypatch, recorded) -> None:
    from copilot.agent.tools import run_search

    monkeypatch.setattr(
        "copilot.agent.tools.search_documents",
        lambda *args, **kwargs: SimpleNamespace(
            passages=[],
            no_relevant_passages=True,
            message="This file never mentions that.",
            best_vector_score=0.2,
        ),
    )
    run_search(
        object(),
        object(),
        SimpleNamespace(
            retrieval_top_k_vector=1,
            retrieval_top_k_fts=1,
            retrieval_final_k=1,
            retrieval_rrf_k=60,
            retrieval_min_similarity=0.55,
            embedding_dim=768,
        ),
        {"query": "discounts"},
        user_id="demo",
    )

    found = _named(recorded, "search_documents")
    assert found.attributes["search.query"] == "discounts"
    assert found.attributes["search.abstained"] is True
    assert found.attributes["search.best_vector_score"] == pytest.approx(0.2)


def test_a_deferred_usage_row_does_not_block_the_caller() -> None:
    started = threading.Event()
    finished = threading.Event()

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def transaction(self):
            return self

        def execute(self, sql, params) -> None:
            started.set()
            time.sleep(0.3)
            finished.set()

    class Pool:
        def connection(self):
            return Conn()

    with usage_scope(pool=Pool(), conversation_id="conv-defer", document_id=None, node="agent"):
        record_model_call(
            kind="embed",
            model="gemini-embedding-001",
            input_tokens=8,
            output_tokens=0,
            latency_ms=20,
            settings=None,
            defer=True,
        )
        assert started.wait(1)
        assert not finished.is_set()
    assert finished.is_set()


def test_the_usage_route_reads_the_total() -> None:
    conn = _TotalConn()

    assert conversation_usage(conn, "conv-1") == {
        "calls": 2,
        "input_tokens": 10,
        "output_tokens": 4,
        "cost_usd": 5.3,
    }


def test_saved_rows_add_up_for_the_conversation() -> None:
    import psycopg

    url = "postgresql://copilot:copilot@localhost:5433/copilot"
    try:
        probe = psycopg.connect(url, connect_timeout=2)
        probe.close()
    except Exception:
        pytest.skip("postgres is not up")
    from copilot.db import apply_migrations, open_pool

    pool = open_pool(url)
    conversation_id = f"usage-{uuid4()}"
    try:
        with pool.connection() as conn:
            apply_migrations(conn)
        with usage_scope(pool=pool, conversation_id=conversation_id, document_id=None, node="agent"):
            record_model_call(
                kind="chat",
                model="gemini-3.5-flash-lite",
                input_tokens=1_000_000,
                output_tokens=0,
                latency_ms=4,
                settings=None,
            )
            record_model_call(
                kind="chat",
                model="gemini-3.5-flash-lite",
                input_tokens=0,
                output_tokens=1_000_000,
                latency_ms=5,
                settings=None,
            )
        with pool.connection() as conn:
            total = conversation_usage(conn, conversation_id)
        assert total["calls"] == 2
        assert total["input_tokens"] == 1_000_000
        assert total["output_tokens"] == 1_000_000
        assert total["cost_usd"] == pytest.approx(2.8)
    finally:
        with pool.connection() as conn:
            with conn.transaction():
                conn.execute(
                    "DELETE FROM llm_usage WHERE conversation_id = %s",
                    (conversation_id,),
                )
        pool.close()


class _Response:
    def __init__(self, text: str) -> None:
        self.text = text
        self.function_calls = None
        self.usage_metadata = None


class _Client:
    def __init__(self, text: str) -> None:
        self.text = text

    def generate(self, contents, *, system_instruction=None, tools=None, temperature=None):
        return PoolResult(value=_Response(self.text), key_index=0, model="fake")


class _PricedClient:
    def generate(self, contents, *, system_instruction=None, tools=None, temperature=None):
        record_model_call(
            kind="chat",
            model="gemini-3.5-flash-lite",
            input_tokens=1_000_000,
            output_tokens=2_000_000,
            latency_ms=12,
            settings=None,
        )
        return PoolResult(value=_Response("Hello."), key_index=0, model="gemini-3.5-flash-lite")


class _Pool:
    def __init__(self) -> None:
        self.params: list[dict] = []

    def connection(self):
        @contextmanager
        def opened():
            yield _InsertConn(self)

        return opened()


class _InsertConn:
    def __init__(self, pool: _Pool) -> None:
        self.pool = pool

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params):
        self.pool.params.append(params)


class _TotalConn:
    def transaction(self):
        return nullcontext()

    def execute(self, sql, params):
        assert "SUM(cost_usd)" in sql
        assert params["conversation_id"] == "conv-1"
        return self

    def fetchone(self):
        return (2, 10, 4, Decimal("5.300000"))


def _install_provider() -> None:
    global _provider
    if _provider is not None:
        return
    _provider = TracerProvider()
    _provider.add_span_processor(RedactingProcessor())
    _provider.add_span_processor(SimpleSpanProcessor(_exporter))
    trace.set_tracer_provider(_provider)


def _named(exporter: InMemorySpanExporter, name: str):
    for item in exporter.get_finished_spans():
        if item.name == name:
            return item
    raise AssertionError(name)
