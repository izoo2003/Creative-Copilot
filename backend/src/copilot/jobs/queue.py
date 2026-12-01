"""Claim uploaded files and record queued, processing, ready, or failed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

CLAIM_SQL = """
UPDATE jobs
SET status = 'processing',
    locked_at = now(),
    locked_by = %(worker)s,
    attempts = attempts + 1
WHERE id = (
    SELECT id
    FROM jobs
    WHERE status = 'queued'
      AND run_after <= now()
    ORDER BY created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
RETURNING *
"""

RECOVER_SQL = """
UPDATE jobs
SET status = 'queued',
    locked_at = NULL,
    locked_by = NULL
WHERE status = 'processing'
  AND locked_at < now() - make_interval(mins => %(minutes)s)
RETURNING id
"""

FAIL_DOCUMENT_SQL = """
UPDATE documents
SET status = 'failed',
    error = %(error)s,
    updated_at = now()
WHERE id = %(document_id)s
"""

_FAIL_JOB_SQL = """
UPDATE jobs
SET status = 'failed',
    locked_at = NULL,
    locked_by = NULL,
    last_error = %(error)s
WHERE id = %(job_id)s
"""

_REQUEUE_SQL = """
UPDATE jobs
SET status = 'queued',
    locked_at = NULL,
    locked_by = NULL,
    last_error = %(error)s,
    run_after = now() + make_interval(secs => %(delay)s)
WHERE id = %(job_id)s
"""

_ENQUEUE_SQL = """
WITH inserted AS (
    INSERT INTO documents (
        user_id, filename, kind, mime, size_bytes, content,
        status, progress, conversation_id
    ) VALUES (
        %(user_id)s, %(filename)s, %(kind)s, %(mime)s, %(size_bytes)s, %(content)s,
        'queued', 0, %(conversation_id)s
    )
    RETURNING id
)
INSERT INTO jobs (document_id, status, max_attempts)
SELECT id, 'queued', %(max_attempts)s FROM inserted
RETURNING document_id
"""

_STAGE_PROGRESS = {"parse": 15, "chunk": 40, "embed": 70, "store": 90}

_STATUS_SQL = """
SELECT id, filename, status, stage, progress, error, page_count, chunk_count
FROM documents
WHERE id = %(document_id)s AND user_id = %(user_id)s
"""

_LIST_SQL = """
SELECT id, filename, status, stage, progress, error, page_count, chunk_count
FROM documents
WHERE user_id = %(user_id)s
ORDER BY created_at DESC
"""

_INSERT_CHUNK = """
INSERT INTO chunks (
    document_id, chunk_index, text, page_start, page_end, section_title, embedding
) VALUES (
    %(document_id)s, %(chunk_index)s, %(text)s, %(page_start)s, %(page_end)s,
    %(section_title)s, %(embedding)s::vector
)
"""


@dataclass(frozen=True)
class Job:
    id: UUID
    document_id: UUID
    attempts: int
    max_attempts: int


@dataclass(frozen=True)
class StoredFile:
    id: UUID
    kind: str
    content: bytes


def failure_outcome(attempts: int, max_attempts: int, *, permanent: bool) -> str:
    """Return failed on a permanent read error or once the last attempt is used."""
    if permanent or attempts >= max_attempts:
        return "failed"
    return "queued"


def retry_delay_seconds(attempts: int) -> int:
    return 2 ** max(attempts - 1, 0)


def lock_is_stale(locked_at: datetime, now: datetime, minutes: int) -> bool:
    """A processing lock older than this can be claimed again."""
    return locked_at < now - timedelta(minutes=minutes)


def enqueue_upload(
    conn: psycopg.Connection,
    *,
    user_id: str,
    filename: str,
    kind: str,
    mime: str,
    content: bytes,
    conversation_id: str | None,
    max_attempts: int,
) -> str:
    """Insert the document and its job in one transaction. Return the document id."""
    with conn.transaction():
        row = conn.execute(
            _ENQUEUE_SQL,
            {
                "user_id": user_id,
                "filename": filename,
                "kind": kind,
                "mime": mime,
                "size_bytes": len(content),
                "content": content,
                "conversation_id": conversation_id,
                "max_attempts": max_attempts,
            },
        ).fetchone()
    if row is None:
        raise RuntimeError("upload was not queued")
    return str(row[0])


def fetch_upload(conn: psycopg.Connection, document_id: UUID, user_id: str) -> dict | None:
    with conn.transaction():
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(_STATUS_SQL, {"document_id": document_id, "user_id": user_id})
            row = cursor.fetchone()
    if row is None:
        return None
    return status_payload(row)


def list_uploads(conn: psycopg.Connection, user_id: str) -> list[dict]:
    with conn.transaction():
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(_LIST_SQL, {"user_id": user_id})
            rows = cursor.fetchall()
    return [status_payload(row) for row in rows]


def status_payload(row: dict) -> dict:
    return {
        "document_id": str(row["id"]),
        "filename": row["filename"],
        "status": row["status"],
        "stage": row["stage"],
        "progress": row["progress"],
        "error": row["error"],
        "page_count": row["page_count"],
        "chunk_count": row["chunk_count"],
    }


def recover_stale(conn: psycopg.Connection, minutes: int) -> int:
    with conn.transaction():
        rows = conn.execute(RECOVER_SQL, {"minutes": minutes}).fetchall()
    return len(rows)


def claim_job(conn: psycopg.Connection, worker_id: str) -> Job | None:
    with conn.transaction():
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(CLAIM_SQL, {"worker": worker_id})
            row = cursor.fetchone()
    if row is None:
        return None
    return Job(
        id=row["id"],
        document_id=row["document_id"],
        attempts=row["attempts"],
        max_attempts=row["max_attempts"],
    )


def load_file(conn: psycopg.Connection, document_id: UUID) -> StoredFile | None:
    with conn.transaction():
        row = conn.execute(
            "SELECT id, kind, content FROM documents WHERE id = %s",
            (document_id,),
        ).fetchone()
    if row is None:
        return None
    return StoredFile(id=row[0], kind=row[1], content=bytes(row[2]))


def mark_stage(
    conn: psycopg.Connection,
    document_id: UUID,
    stage: str,
    *,
    page_count: int | None = None,
) -> None:
    progress = _STAGE_PROGRESS[stage]
    with conn.transaction():
        if page_count is None:
            conn.execute(
                """
                UPDATE documents
                SET status = 'processing', stage = %s, progress = %s,
                    error = NULL, updated_at = now()
                WHERE id = %s
                """,
                (stage, progress, document_id),
            )
            return
        conn.execute(
            """
            UPDATE documents
            SET status = 'processing', stage = %s, progress = %s,
                page_count = %s, error = NULL, updated_at = now()
            WHERE id = %s
            """,
            (stage, progress, page_count, document_id),
        )


def store_ready(
    conn: psycopg.Connection,
    *,
    document_id: UUID,
    job_id: UUID,
    chunks: list,
    vectors: list[list[float]],
    page_count: int,
) -> None:
    """Replace this document's chunks and mark the upload ready."""
    with conn.transaction():
        conn.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
        for chunk, vector in zip(chunks, vectors, strict=True):
            conn.execute(
                _INSERT_CHUNK,
                {
                    "document_id": document_id,
                    "chunk_index": chunk.index,
                    "text": chunk.text,
                    "page_start": chunk.page_start,
                    "page_end": chunk.page_end,
                    "section_title": chunk.section_title,
                    "embedding": vector_literal(vector),
                },
            )
        conn.execute(
            """
            UPDATE documents
            SET status = 'ready', stage = 'store', progress = 100,
                error = NULL, page_count = %s, chunk_count = %s, updated_at = now()
            WHERE id = %s
            """,
            (page_count, len(chunks), document_id),
        )
        conn.execute(
            """
            UPDATE jobs
            SET status = 'done', locked_at = NULL, locked_by = NULL, last_error = NULL
            WHERE id = %s
            """,
            (job_id,),
        )


def record_failure(
    conn: psycopg.Connection,
    job: Job,
    message: str,
    *,
    permanent: bool,
) -> str:
    """Queue another attempt, or mark the document failed."""
    outcome = failure_outcome(job.attempts, job.max_attempts, permanent=permanent)
    with conn.transaction():
        if outcome == "failed":
            conn.execute(_FAIL_JOB_SQL, {"error": message, "job_id": job.id})
            conn.execute(
                FAIL_DOCUMENT_SQL,
                {"error": message, "document_id": job.document_id},
            )
            return outcome
        conn.execute(
            _REQUEUE_SQL,
            {
                "error": message,
                "delay": retry_delay_seconds(job.attempts),
                "job_id": job.id,
            },
        )
    return outcome


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{float(value):.8g}" for value in values) + "]"
