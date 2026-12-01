"""Postgres connection pool and the SQL migration runner."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import psycopg
from psycopg_pool import ConnectionPool

log = logging.getLogger(__name__)

_SCHEMA_MIGRATIONS = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def migrations_dir() -> Path:
    """Directory of numbered SQL files.

    Source checkouts keep them in ``backend/migrations``. The image also
    copies that directory to ``/app/migrations`` when the package itself
    is installed outside the source tree.
    """
    source_layout = Path(__file__).resolve().parents[2] / "migrations"
    if source_layout.is_dir():
        return source_layout
    container_layout = Path("/app/migrations")
    if container_layout.is_dir():
        return container_layout
    return source_layout


def sql_statements(script: str) -> list[str]:
    """Split a SQL script on semicolons that are not inside quotes or comments."""
    statements: list[str] = []
    current: list[str] = []
    i = 0
    length = len(script)

    while i < length:
        char = script[i]
        nxt = script[i + 1] if i + 1 < length else ""

        if char == "-" and nxt == "-":
            i += 2
            while i < length and script[i] != "\n":
                i += 1
            continue

        if char == "/" and nxt == "*":
            i += 2
            while i + 1 < length and not (script[i] == "*" and script[i + 1] == "/"):
                i += 1
            i = min(i + 2, length)
            continue

        if char == "'":
            current.append(char)
            i += 1
            while i < length:
                current.append(script[i])
                if script[i] == "'":
                    if i + 1 < length and script[i + 1] == "'":
                        current.append(script[i + 1])
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue

        if char == "$":
            tag_end = script.find("$", i + 1)
            tag_body = script[i + 1 : tag_end] if tag_end != -1 else None
            if tag_body is not None and all(c.isalnum() or c == "_" for c in tag_body):
                tag = script[i : tag_end + 1]
                close = script.find(tag, tag_end + 1)
                if close == -1:
                    current.append(script[i:])
                    i = length
                    break
                current.append(script[i : close + len(tag)])
                i = close + len(tag)
                continue

        if char == ";":
            text = "".join(current).strip()
            if text:
                statements.append(text)
            current = []
            i += 1
            continue

        current.append(char)
        i += 1

    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


def open_pool(database_url: str) -> ConnectionPool:
    """Open a pool, retrying while Postgres is still starting."""
    last_error: Exception | None = None
    for attempt in range(1, 16):
        pool: ConnectionPool | None = None
        try:
            with psycopg.connect(database_url, connect_timeout=8) as conn:
                conn.execute("SELECT 1")
            pool = ConnectionPool(
                conninfo=database_url,
                min_size=1,
                max_size=5,
                open=True,
                timeout=10,
                kwargs={"connect_timeout": 8},
            )
            pool.wait(timeout=10)
            return pool
        except Exception as exc:
            last_error = exc
            if pool is not None:
                pool.close()
            log.warning("database is not ready (attempt %s): %s", attempt, type(exc).__name__)
            time.sleep(1)
    assert last_error is not None
    raise last_error


def apply_migrations(conn: psycopg.Connection) -> list[str]:
    """Apply pending ``migrations/*.sql`` files. Return the filenames just applied."""
    directory = migrations_dir()
    if not directory.is_dir():
        raise FileNotFoundError(f"migrations directory not found: {directory}")

    files = sorted(path for path in directory.glob("*.sql") if path.is_file())
    if not files:
        raise FileNotFoundError(f"no migration files in {directory}")

    with conn.transaction():
        conn.execute(_SCHEMA_MIGRATIONS)

    # Commit this read on its own. A following migration must not become a
    # savepoint inside this transaction, or the pool would roll the file back.
    with conn.transaction():
        applied = {
            row[0]
            for row in conn.execute("SELECT filename FROM schema_migrations").fetchall()
        }
    newly_applied: list[str] = []
    for path in files:
        if path.name in applied:
            continue
        statements = sql_statements(path.read_text(encoding="utf-8"))
        with conn.transaction():
            for statement in statements:
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migrations (filename) VALUES (%s)",
                (path.name,),
            )
        newly_applied.append(path.name)
        log.info("applied migration %s", path.name)
    return newly_applied
