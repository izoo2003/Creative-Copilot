"""Read one claimed upload and store its chunks."""

from __future__ import annotations

import logging
from contextlib import nullcontext

from copilot.ingestion.chunk import chunk_pages
from copilot.ingestion.embed import TASK_DOCUMENT, embed_texts
from copilot.ingestion.parse import DocumentReadError, parse_document
from copilot.jobs.queue import Job, load_file, mark_stage, store_ready
from copilot.llm.client import GeminiClient
from copilot.obs.spans import session_scope, span
from copilot.obs.usage import usage_scope

log = logging.getLogger(__name__)


def process_job(conn, client: GeminiClient, job: Job, settings, *, pool=None) -> None:
    """Move one document through parse, chunk, embed, and store."""
    conversation_id = _conversation_id(conn, job.document_id)
    document_id = str(job.document_id)
    scope = (
        usage_scope(
            pool=pool,
            conversation_id=conversation_id,
            document_id=document_id,
            node="ingest",
        )
        if pool is not None
        else nullcontext()
    )
    with scope:
        with session_scope(conversation_id):
            with span("upload", **{"document.id": document_id, "session.id": conversation_id}):
                stored = load_file(conn, job.document_id)
                if stored is None:
                    raise DocumentReadError("This file could not be read.")

                with span("parse"):
                    mark_stage(conn, stored.id, "parse")
                    parsed = parse_document(stored.kind, stored.content)
                with span("chunk"):
                    mark_stage(conn, stored.id, "chunk", page_count=parsed.page_count)
                    chunks = chunk_pages(
                        parsed.pages,
                        target_tokens=settings.chunk_target_tokens,
                        overlap_tokens=settings.chunk_overlap_tokens,
                    )
                if not chunks:
                    raise DocumentReadError("This file has no text.")

                with span("embed"):
                    mark_stage(conn, stored.id, "embed")
                    vectors = embed_texts(
                        client,
                        [chunk.text for chunk in chunks],
                        batch_size=settings.embed_batch_size,
                        dim=settings.embedding_dim,
                        task_type=TASK_DOCUMENT,
                    )
                with span("store"):
                    mark_stage(conn, stored.id, "store")
                    store_ready(
                        conn,
                        document_id=stored.id,
                        job_id=job.id,
                        chunks=chunks,
                        vectors=vectors,
                        page_count=parsed.page_count,
                    )
    log.info("upload %s ready with %s chunks", stored.id, len(chunks))


def _conversation_id(conn, document_id) -> str | None:
    with conn.transaction():
        row = conn.execute(
            "SELECT conversation_id FROM documents WHERE id = %s",
            (document_id,),
        ).fetchone()
    if row is None or row[0] is None:
        return None
    return str(row[0])
