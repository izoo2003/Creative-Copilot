"""Hybrid search names the file and page, or says the file never mentions it."""

import threading
from contextlib import nullcontext

import pytest

from copilot.ingestion.embed import TASK_DOCUMENT, TASK_QUERY, embed_texts
from copilot.llm.pool import PoolResult
from copilot.retrieval.rrf import fuse_ranks
from copilot.retrieval.search import (
    FILE_NEVER_MENTIONS,
    LIBRARY_NEVER_MENTIONS,
    NOT_HERE,
    NOT_READY,
    ChunkHit,
    availability_message,
    build_fts_sql,
    build_vector_sql,
    clean_document_ids,
    decide_search,
    embed_query,
    format_passage,
    format_result,
    search_documents,
)


def test_fusion_puts_a_shared_chunk_first() -> None:
    fused = fuse_ranks(["a", "b", "c"], ["b", "d"], k=60, limit=6)

    assert [chunk_id for chunk_id, _score in fused] == ["b", "a", "d", "c"]


def test_a_chunk_is_counted_once_in_each_list() -> None:
    fused = fuse_ranks(["a", "a", "b"], [], k=60, limit=6)

    assert [chunk_id for chunk_id, _score in fused] == ["a", "b"]
    assert fused[0][1] == pytest.approx(1 / 61)


def test_equal_ranks_break_by_chunk_id() -> None:
    fused = fuse_ranks(["b"], ["a"], k=60, limit=6)

    assert [chunk_id for chunk_id, _score in fused] == ["a", "b"]


def test_sql_searches_only_ready_uploads() -> None:
    vector_sql = build_vector_sql(document_filter=False)
    fts_sql = build_fts_sql(document_filter=False)

    assert "d.status = 'ready'" in vector_sql
    assert "d.user_id = %(user_id)s" in vector_sql
    assert "<=>" in vector_sql
    assert "document_ids" not in vector_sql
    assert "d.status = 'ready'" in fts_sql
    assert "websearch_to_tsquery('english', %(query)s)" in fts_sql
    assert "document_ids" not in fts_sql


def test_sql_can_target_one_upload() -> None:
    vector_sql = build_vector_sql(document_filter=True)
    fts_sql = build_fts_sql(document_filter=True)

    assert "c.document_id = ANY(%(document_ids)s)" in vector_sql
    assert "c.document_id = ANY(%(document_ids)s)" in fts_sql
    assert "d.status = 'ready'" in vector_sql


def test_citations_name_the_file_and_page() -> None:
    result = decide_search(
        [_hit("b", 2, similarity=0.9), _hit("a", 1, similarity=0.8)],
        [_hit("a", 1, similarity=None)],
        rrf_k=60,
        final_k=6,
        min_similarity=0.55,
        one_file=True,
    )

    assert [item.cite_id for item in result.passages] == ["C1", "C2"]
    assert result.passages[0].document_name == "guide.txt"
    assert result.passages[0].page_start == 1
    assert result.passages[0].fts_hit is True
    assert result.no_relevant_passages is False
    assert format_result(result).splitlines()[0] == "C1  guide.txt  page 1"


def test_a_span_names_both_pages() -> None:
    passage_line = format_passage(
        decide_search(
            [_hit("a", 2, page_end=3, similarity=0.9)],
            [],
            rrf_k=60,
            final_k=6,
            min_similarity=0.55,
            one_file=True,
        ).passages[0]
    )

    assert passage_line == "C1  guide.txt  pages 2-3"


def test_a_file_that_never_mentions_the_topic_cites_nothing() -> None:
    result = decide_search(
        [_hit("a", 1, similarity=0.2)],
        [],
        rrf_k=60,
        final_k=6,
        min_similarity=0.55,
        one_file=True,
    )

    assert result.passages == []
    assert result.no_relevant_passages is True
    assert result.message == FILE_NEVER_MENTIONS
    assert result.best_vector_score == 0.2
    assert format_result(result) == "This file never mentions that."
    assert "C1" not in format_result(result)


def test_the_library_message_covers_every_ready_file() -> None:
    result = decide_search(
        [],
        [],
        rrf_k=60,
        final_k=6,
        min_similarity=0.55,
        one_file=False,
    )

    assert result.message == LIBRARY_NEVER_MENTIONS
    assert result.no_relevant_passages is True


def test_an_exact_term_stays_when_the_vector_score_is_low() -> None:
    result = decide_search(
        [_hit("a", 4, similarity=0.1)],
        [_hit("a", 4, similarity=None)],
        rrf_k=60,
        final_k=6,
        min_similarity=0.55,
        one_file=True,
    )

    assert result.no_relevant_passages is False
    assert result.passages[0].cite_id == "C1"
    assert result.passages[0].page_start == 4
    assert result.passages[0].vector_score == 0.1
    assert result.passages[0].fts_hit is True
    assert format_result(result) == "C1  guide.txt  page 4"


def test_similarity_at_the_threshold_is_kept() -> None:
    result = decide_search(
        [_hit("a", 3, similarity=0.55)],
        [],
        rrf_k=60,
        final_k=6,
        min_similarity=0.55,
        one_file=True,
    )

    assert result.passages[0].page_start == 3
    assert result.no_relevant_passages is False


def test_a_missing_upload_is_not_an_absent_topic() -> None:
    assert availability_message(["doc-1"], {}) == NOT_HERE
    assert availability_message(["doc-1"], {"doc-1": "processing"}) == NOT_READY
    assert availability_message(["doc-1"], {"doc-1": "ready"}) is None


def test_an_empty_document_filter_is_rejected() -> None:
    with pytest.raises(ValueError):
        clean_document_ids([])
    with pytest.raises(ValueError):
        search_documents(None, None, "   ")


def test_stored_chunks_use_the_document_task_type() -> None:
    client = _RecordingClient()

    embed_texts(client, ["Write in a calm voice."], batch_size=8, dim=2)

    assert client.task_type == TASK_DOCUMENT


def test_a_question_uses_the_query_task_type() -> None:
    client = _RecordingClient()

    vector = embed_query(client, "main rules", dim=2)
    again = embed_query(client, "main rules", dim=2)
    embed_query(client, "other rules", dim=2)

    assert client.task_type == TASK_QUERY
    assert client.texts == ["other rules"]
    assert client.calls == 2
    assert vector == [0.25, 0.5]
    assert again == vector


def test_full_text_search_runs_while_the_question_embeds() -> None:
    barrier = threading.Barrier(2, timeout=2)
    client = _BarrierClient(barrier)

    result = search_documents(_BarrierConn(barrier), client, "overlap question", dim=2)

    assert client.calls == 1
    assert result.no_relevant_passages is True
    assert result.message == LIBRARY_NEVER_MENTIONS


def _hit(
    chunk_id: str,
    page: int,
    *,
    page_end: int | None = None,
    similarity: float | None,
) -> ChunkHit:
    return ChunkHit(
        chunk_id=chunk_id,
        document_id="doc-1",
        document_name="guide.txt",
        page_start=page,
        page_end=page if page_end is None else page_end,
        section_title="Voice",
        text="Write in a calm voice.",
        similarity=similarity,
    )


class _Values:
    def __init__(self, values: list[float]) -> None:
        self.values = values


class _Response:
    def __init__(self) -> None:
        self.embeddings = [_Values([0.25, 0.5])]


class _RecordingClient:
    def __init__(self) -> None:
        self.task_type: str | None = None
        self.texts: list[str] | None = None
        self.calls = 0

    def embed(self, texts: list[str], *, task_type: str | None = None) -> PoolResult:
        self.calls += 1
        self.texts = texts
        self.task_type = task_type
        return PoolResult(value=_Response(), key_index=0, model="embed")


class _BarrierConn:
    def __init__(self, barrier: threading.Barrier) -> None:
        self.barrier = barrier

    def transaction(self):
        return nullcontext()

    def cursor(self, row_factory=None):
        return _BarrierCursor(self)


class _BarrierCursor:
    def __init__(self, conn: _BarrierConn) -> None:
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, sql: str, params) -> None:
        if "websearch_to_tsquery" in sql:
            self._conn.barrier.wait()

    def fetchall(self) -> list:
        return []


class _BarrierClient:
    def __init__(self, barrier: threading.Barrier) -> None:
        self.barrier = barrier
        self.calls = 0

    def embed(self, texts: list[str], *, task_type: str | None = None) -> PoolResult:
        self.calls += 1
        self.barrier.wait()
        return PoolResult(value=_Response(), key_index=0, model="embed")
