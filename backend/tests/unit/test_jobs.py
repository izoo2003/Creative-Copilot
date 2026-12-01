"""The queue claims one unlocked job and fails the document on the last attempt."""

from datetime import datetime, timedelta, timezone

from copilot.jobs.queue import CLAIM_SQL, FAIL_DOCUMENT_SQL, RECOVER_SQL, failure_outcome, lock_is_stale


def test_claim_skips_locked_rows() -> None:
    assert "FOR UPDATE SKIP LOCKED" in CLAIM_SQL
    assert "status = 'queued'" in CLAIM_SQL
    assert "ORDER BY created_at" in CLAIM_SQL


def test_stale_lock_can_run_again() -> None:
    now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    stale = now - timedelta(minutes=6)
    fresh = now - timedelta(minutes=4)

    assert lock_is_stale(stale, now, 5)
    assert not lock_is_stale(fresh, now, 5)
    assert "status = 'processing'" in RECOVER_SQL
    assert "status = 'queued'" in RECOVER_SQL


def test_third_failure_marks_the_document_failed() -> None:
    assert failure_outcome(1, 3, permanent=False) == "queued"
    assert failure_outcome(2, 3, permanent=False) == "queued"
    assert failure_outcome(3, 3, permanent=False) == "failed"
    assert "status = 'failed'" in FAIL_DOCUMENT_SQL
