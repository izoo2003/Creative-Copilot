"""Conversation rows. The checkpoint holds the messages and the last ad ids."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

_TITLE_LIMIT = 80
CHAT_LIMIT = 5

_COUNT = """
SELECT count(*)
FROM conversations
WHERE user_id = %(user_id)s
"""

_INSERT = """
INSERT INTO conversations (user_id)
VALUES (%(user_id)s)
RETURNING id
"""

_LIST = """
SELECT id, title, created_at, updated_at
FROM conversations
WHERE user_id = %(user_id)s
ORDER BY updated_at DESC
"""

_OWNED = """
SELECT id
FROM conversations
WHERE id = %(id)s AND user_id = %(user_id)s
"""

_TOUCH = """
UPDATE conversations
SET title = COALESCE(title, %(title)s),
    updated_at = now()
WHERE id = %(id)s AND user_id = %(user_id)s
RETURNING id
"""

_DELETE = """
DELETE FROM conversations
WHERE id = %(id)s AND user_id = %(user_id)s
RETURNING id
"""

_READY = """
SELECT id, filename
FROM documents
WHERE user_id = %(user_id)s AND status = 'ready'
ORDER BY created_at
"""


def conversation_title(message: str) -> str:
    """The first message, trimmed to one short line."""
    text = " ".join(message.split())
    if len(text) <= _TITLE_LIMIT:
        return text
    return text[: _TITLE_LIMIT - 1].rstrip() + "…"


def create_conversation(conn: psycopg.Connection, user_id: str) -> str | None:
    """Insert one chat. Return None when this visitor already has five."""
    with conn.transaction():
        count = conn.execute(_COUNT, {"user_id": user_id}).fetchone()
        if count is not None and int(count[0]) >= CHAT_LIMIT:
            return None
        row = conn.execute(_INSERT, {"user_id": user_id}).fetchone()
    if row is None:
        raise RuntimeError("conversation was not created")
    return str(row[0])


def list_conversations(conn: psycopg.Connection, user_id: str) -> list[dict]:
    with conn.transaction():
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(_LIST, {"user_id": user_id})
            rows = cursor.fetchall()
    return [_conversation_row(row) for row in rows]


def conversation_owned(conn: psycopg.Connection, conversation_id: UUID, user_id: str) -> bool:
    with conn.transaction():
        row = conn.execute(
            _OWNED,
            {"id": conversation_id, "user_id": user_id},
        ).fetchone()
    return row is not None


def delete_conversation(
    conn: psycopg.Connection,
    conversation_id: UUID,
    user_id: str,
) -> bool:
    """Remove one owned conversation. Return whether a row was deleted."""
    with conn.transaction():
        row = conn.execute(
            _DELETE,
            {"id": conversation_id, "user_id": user_id},
        ).fetchone()
    return row is not None


def touch_conversation(
    conn: psycopg.Connection,
    conversation_id: UUID,
    user_id: str,
    title: str,
) -> bool:
    """Set the title on the first message. Return whether this user owns the row."""
    with conn.transaction():
        row = conn.execute(
            _TOUCH,
            {"id": conversation_id, "user_id": user_id, "title": title},
        ).fetchone()
    return row is not None


def list_ready_documents(conn: psycopg.Connection, user_id: str) -> list[dict]:
    with conn.transaction():
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(_READY, {"user_id": user_id})
            rows = cursor.fetchall()
    return [{"document_id": str(row["id"]), "filename": row["filename"]} for row in rows]


def _conversation_row(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "title": row["title"],
        "created_at": _timestamp(row["created_at"]),
        "updated_at": _timestamp(row["updated_at"]),
    }


def _timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()
