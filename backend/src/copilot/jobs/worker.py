"""Claim queued uploads until the process is asked to stop."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading

from copilot.db import open_pool
from copilot.ingestion.parse import DocumentReadError
from copilot.ingestion.pipeline import process_job
from copilot.jobs.queue import claim_job, record_failure, recover_stale
from copilot.llm.client import GeminiClient

log = logging.getLogger(__name__)

_READ_FAILED = "The file could not be read."


def run_once(conn, client: GeminiClient, settings, worker_id: str, pool=None) -> bool:
    """Recover a stale lock, claim one job, and read it. Return whether a job ran."""
    recovered = recover_stale(conn, settings.job_stale_lock_minutes)
    if recovered:
        log.info("returned %s stale upload locks to the queue", recovered)
    job = claim_job(conn, worker_id)
    if job is None:
        return False
    log.info("claimed upload %s attempt %s", job.document_id, job.attempts)
    try:
        process_job(conn, client, job, settings, pool=pool)
    except DocumentReadError as exc:
        log.warning("upload %s rejected: %s", job.document_id, exc)
        record_failure(conn, job, str(exc), permanent=True)
    except Exception:
        log.exception("upload %s failed", job.document_id)
        record_failure(conn, job, _READ_FAILED, permanent=False)
    return True


def poll_until(stop: threading.Event, settings, client: GeminiClient, pool, worker_id: str | None = None) -> None:
    """Claim jobs until ``stop`` is set. The caller owns ``pool`` and any signal handlers."""
    if worker_id is None:
        worker_id = f"{socket.gethostname()}:{os.getpid()}"
    log.info("upload worker %s started", worker_id)
    try:
        while not stop.is_set():
            worked = False
            try:
                with pool.connection() as conn:
                    worked = run_once(conn, client, settings, worker_id, pool)
            except Exception:
                log.exception("upload worker %s tick failed", worker_id)
            if worked or stop.is_set():
                continue
            stop.wait(settings.job_poll_interval_s)
    finally:
        log.info("upload worker %s stopped", worker_id)


def serve(settings=None) -> None:
    """Poll until SIGTERM or SIGINT."""
    if settings is None:
        from copilot.config import get_settings

        settings = get_settings()
    stop = threading.Event()

    def request_stop(_signum: int, _frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    from copilot.obs.tracing import setup_tracing

    setup_tracing(settings)
    client = GeminiClient(settings)
    pool = open_pool(settings.database_url)
    try:
        poll_until(stop, settings, client, pool)
    finally:
        pool.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    serve()


if __name__ == "__main__":
    main()
