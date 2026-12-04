"""Search ready uploads and name the file and page."""

from __future__ import annotations

import contextvars
import threading
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID
from weakref import WeakKeyDictionary

import psycopg
from psycopg.rows import dict_row

from copilot.ads.seed import DEMO_USER
from copilot.ingestion.embed import TASK_QUERY, read_embeddings
from copilot.jobs.queue import vector_literal
from copilot.llm.client import GeminiClient
from copilot.retrieval.rrf import fuse_ranks

FILE_NEVER_MENTIONS = "This file never mentions that."
LIBRARY_NEVER_MENTIONS = "These files never mention that."
NOT_HERE = "That upload is not here."
NOT_READY = "That upload is not ready."

_QUERY_CACHE_MAX = 128
_query_caches: WeakKeyDictionary = WeakKeyDictionary()
_query_cache_lock = threading.Lock()

_COLUMNS = """\
    c.id,
    c.document_id,
    d.filename,
    c.page_start,
    c.page_end,
    c.section_title,
    c.text"""

_STATUS_SQL = """
SELECT id, status
FROM documents
WHERE user_id = %(user_id)s
  AND id = ANY(%(document_ids)s)
"""


@dataclass(frozen=True)
class ChunkHit:
    chunk_id: str
    document_id: str
    document_name: str
    page_start: int
    page_end: int
    section_title: str | None
    text: str
    similarity: float | None


@dataclass(frozen=True)
class Passage:
    cite_id: str
    document_id: str
    document_name: str
    page_start: int
    page_end: int
    section_title: str | None
    text: str
    vector_score: float | None
    fts_hit: bool


@dataclass(frozen=True)
class SearchResult:
    passages: list[Passage]
    no_relevant_passages: bool
    message: str
    best_vector_score: float | None


def build_vector_sql(*, document_filter: bool) -> str:
    """Cosine neighbours among ready uploads. Similarity is ``1 - distance``."""
    columns = _COLUMNS + ",\n    1 - (c.embedding <=> %(embedding)s::vector) AS similarity"
    return (
        f"SELECT\n{columns}\n"
        f"FROM chunks c\n"
        f"JOIN documents d ON d.id = c.document_id\n"
        f"{_where(document_filter)}\n"
        f"ORDER BY c.embedding <=> %(embedding)s::vector\n"
        f"LIMIT %(limit)s"
    )


def build_fts_sql(*, document_filter: bool) -> str:
    """Exact-term hits. ``websearch_to_tsquery`` keeps the question as data."""
    clauses = _filters(document_filter)
    clauses.append("c.tsv @@ websearch_to_tsquery('english', %(query)s)")
    return (
        f"SELECT\n{_COLUMNS}\n"
        f"FROM chunks c\n"
        f"JOIN documents d ON d.id = c.document_id\n"
        f"{_where_clauses(clauses)}\n"
        f"ORDER BY ts_rank_cd(c.tsv, websearch_to_tsquery('english', %(query)s)) DESC, c.id\n"
        f"LIMIT %(limit)s"
    )


def should_abstain(
    *,
    fts_count: int,
    best_similarity: float | None,
    threshold: float,
) -> bool:
    """Abstain only when no exact term hit and the best vector score is too low.

    A full-text hit stays even when its vector score is low. An exact rule
    number should not be dropped because the embedding is unsure.
    """
    if fts_count > 0:
        return False
    if best_similarity is None:
        return True
    return best_similarity < threshold


def availability_message(requested: Sequence[str], found: Mapping[str, str]) -> str | None:
    """A missing or unfinished upload is not the same as a topic the file skips."""
    if any(item not in found for item in requested):
        return NOT_HERE
    if any(found[item] != "ready" for item in requested):
        return NOT_READY
    return None


def decide_search(
    vector_hits: Sequence[ChunkHit],
    fts_hits: Sequence[ChunkHit],
    *,
    rrf_k: int,
    final_k: int,
    min_similarity: float,
    one_file: bool,
) -> SearchResult:
    """Fuse the two lists, or say the file never mentions the topic."""
    best = _best_similarity(vector_hits)
    fts_ids = _unique_ids(fts_hits)
    if should_abstain(fts_count=len(fts_ids), best_similarity=best, threshold=min_similarity):
        message = FILE_NEVER_MENTIONS if one_file else LIBRARY_NEVER_MENTIONS
        return SearchResult([], True, message, best)

    fused = fuse_ranks(
        _unique_ids(vector_hits),
        fts_ids,
        k=rrf_k,
        limit=final_k,
    )
    by_id = {hit.chunk_id: hit for hit in fts_hits}
    for hit in vector_hits:
        by_id[hit.chunk_id] = hit
    fts_set = set(fts_ids)
    passages = [
        _passage(index, by_id[chunk_id], chunk_id in fts_set)
        for index, (chunk_id, _score) in enumerate(fused, start=1)
    ]
    return SearchResult(passages, False, "", best)


def embed_query(client: GeminiClient, text: str, *, dim: int) -> list[float]:
    """Embed one question with the retrieval-query task type.

    The same question and dimension reuse the previous vector. Gemini returns
    the same embedding for that pair, and a second round trip is wasted time.
    """
    cache = _cache_for(client)
    key = (text, dim)
    with _query_cache_lock:
        cached = cache.get(key)
        if cached is not None:
            cache.move_to_end(key)
            return list(cached)
    result = client.embed([text], task_type=TASK_QUERY)
    vector = read_embeddings(result.value, count=1, dim=dim)[0]
    with _query_cache_lock:
        cache[key] = tuple(vector)
        cache.move_to_end(key)
        while len(cache) > _QUERY_CACHE_MAX:
            cache.popitem(last=False)
    return vector


def search_documents(
    conn: psycopg.Connection,
    client: GeminiClient,
    query: str,
    *,
    document_ids: Sequence[str] | None = None,
    user_id: str = DEMO_USER,
    top_k_vector: int = 20,
    top_k_fts: int = 20,
    final_k: int = 6,
    rrf_k: int = 60,
    min_similarity: float = 0.55,
    dim: int = 768,
) -> SearchResult:
    """Search the user's ready uploads. Each hit names the file and the page."""
    question = _query(query)
    owner = _user_id(user_id)
    ids = clean_document_ids(document_ids)
    _count(top_k_vector, "top_k_vector")
    _count(top_k_fts, "top_k_fts")
    _count(final_k, "final_k")
    _count(rrf_k, "rrf_k")
    _similarity(min_similarity)
    _count(dim, "dim")

    if ids is not None:
        with conn.transaction():
            found = _statuses(conn, owner, ids)
        message = availability_message([str(item) for item in ids], found)
        if message is not None:
            return SearchResult([], False, message, None)

    embedding, fts_hits = _embed_while_searching_terms(
        conn, client, question, owner, ids, top_k_fts, dim
    )
    with conn.transaction():
        vector_hits = _vector_hits(conn, embedding, owner, ids, top_k_vector)
    return decide_search(
        vector_hits,
        fts_hits,
        rrf_k=rrf_k,
        final_k=final_k,
        min_similarity=min_similarity,
        one_file=ids is not None and len(ids) == 1,
    )


def format_passage(passage: Passage) -> str:
    if passage.page_start == passage.page_end:
        pages = f"page {passage.page_start}"
    else:
        pages = f"pages {passage.page_start}-{passage.page_end}"
    return f"{passage.cite_id}  {passage.document_name}  {pages}"


def format_result(result: SearchResult) -> str:
    if result.passages:
        return "\n".join(format_passage(passage) for passage in result.passages)
    return result.message


def clean_document_ids(document_ids: Sequence[str] | None) -> list[UUID] | None:
    if document_ids is None:
        return None
    if isinstance(document_ids, str) or not isinstance(document_ids, Sequence):
        raise ValueError("document_ids must be a list of document id strings")
    if not document_ids:
        raise ValueError("document_ids must list at least one document")
    parsed: list[UUID] = []
    for item in document_ids:
        if type(item) is not str:
            raise ValueError("document_ids must be a list of document id strings")
        try:
            parsed.append(UUID(item))
        except ValueError:
            raise ValueError("document_ids must be a list of document id strings") from None
    return parsed


def _filters(document_filter: bool) -> list[str]:
    clauses = ["d.user_id = %(user_id)s", "d.status = 'ready'"]
    if document_filter:
        clauses.append("c.document_id = ANY(%(document_ids)s)")
    return clauses


def _where(document_filter: bool) -> str:
    return _where_clauses(_filters(document_filter))


def _where_clauses(clauses: list[str]) -> str:
    head, *rest = clauses
    lines = [f"WHERE {head}"]
    lines.extend(f"  AND {clause}" for clause in rest)
    return "\n".join(lines)


def _best_similarity(hits: Sequence[ChunkHit]) -> float | None:
    scores = [hit.similarity for hit in hits if hit.similarity is not None]
    if not scores:
        return None
    return max(scores)


def _unique_ids(hits: Sequence[ChunkHit]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for hit in hits:
        if hit.chunk_id in seen:
            continue
        seen.add(hit.chunk_id)
        ordered.append(hit.chunk_id)
    return ordered


def _passage(index: int, hit: ChunkHit, fts_hit: bool) -> Passage:
    return Passage(
        cite_id=f"C{index}",
        document_id=hit.document_id,
        document_name=hit.document_name,
        page_start=hit.page_start,
        page_end=hit.page_end,
        section_title=hit.section_title,
        text=hit.text,
        vector_score=hit.similarity,
        fts_hit=fts_hit,
    )


def _cache_for(client: object) -> OrderedDict:
    with _query_cache_lock:
        cache = _query_caches.get(client)
        if cache is None:
            cache = OrderedDict()
            _query_caches[client] = cache
        return cache


def _embed_while_searching_terms(
    conn: psycopg.Connection,
    client: GeminiClient,
    question: str,
    user_id: str,
    document_ids: list[UUID] | None,
    limit: int,
    dim: int,
) -> tuple[list[float], list[ChunkHit]]:
    """Full-text search does not need the vector. Run it while Gemini embeds."""
    box: dict[str, object] = {}
    copied = contextvars.copy_context()

    def run_embed() -> None:
        try:
            box["embedding"] = embed_query(client, question, dim=dim)
        except BaseException as exc:
            box["error"] = exc

    thread = threading.Thread(
        target=copied.run,
        args=(run_embed,),
        name="query-embed",
        daemon=True,
    )
    thread.start()
    fts_error: BaseException | None = None
    fts_hits: list[ChunkHit] = []
    try:
        with conn.transaction():
            fts_hits = _fts_hits(conn, question, user_id, document_ids, limit)
    except BaseException as exc:
        fts_error = exc
    thread.join()
    embed_error = box.get("error")
    if isinstance(embed_error, BaseException):
        raise embed_error
    if fts_error is not None:
        raise fts_error
    embedding = box.get("embedding")
    if not isinstance(embedding, list):
        raise RuntimeError("query embedding did not finish")
    return embedding, fts_hits


def _statuses(conn: psycopg.Connection, user_id: str, document_ids: list[UUID]) -> dict[str, str]:
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(_STATUS_SQL, {"user_id": user_id, "document_ids": document_ids})
        rows = cursor.fetchall()
    return {str(row["id"]): row["status"] for row in rows}


def _vector_hits(
    conn: psycopg.Connection,
    embedding: list[float],
    user_id: str,
    document_ids: list[UUID] | None,
    limit: int,
) -> list[ChunkHit]:
    params: dict[str, object] = {
        "user_id": user_id,
        "embedding": vector_literal(embedding),
        "limit": limit,
    }
    if document_ids is not None:
        params["document_ids"] = document_ids
    return _hits(conn, build_vector_sql(document_filter=document_ids is not None), params, scored=True)


def _fts_hits(
    conn: psycopg.Connection,
    query: str,
    user_id: str,
    document_ids: list[UUID] | None,
    limit: int,
) -> list[ChunkHit]:
    params: dict[str, object] = {"user_id": user_id, "query": query, "limit": limit}
    if document_ids is not None:
        params["document_ids"] = document_ids
    return _hits(conn, build_fts_sql(document_filter=document_ids is not None), params, scored=False)


def _hits(
    conn: psycopg.Connection,
    sql: str,
    params: dict[str, object],
    *,
    scored: bool,
) -> list[ChunkHit]:
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return [_hit(row, scored=scored) for row in rows]


def _hit(row: dict, *, scored: bool) -> ChunkHit:
    similarity = float(row["similarity"]) if scored else None
    return ChunkHit(
        chunk_id=str(row["id"]),
        document_id=str(row["document_id"]),
        document_name=row["filename"],
        page_start=row["page_start"],
        page_end=row["page_end"],
        section_title=row["section_title"],
        text=row["text"],
        similarity=similarity,
    )


def _query(value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError("query must be a non-empty string")
    return value.strip()


def _user_id(value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError("user_id must be a non-empty string")
    return value


def _count(value: int, label: str) -> int:
    if isinstance(value, bool) or type(value) is not int or value < 1:
        raise ValueError(f"{label} must be an integer of at least 1")
    return value


def _similarity(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("min_similarity must be a number from 0 to 1")
    if not 0 <= float(value) <= 1:
        raise ValueError("min_similarity must be a number from 0 to 1")
    return float(value)
