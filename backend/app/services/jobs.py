"""A durable job queue in Postgres. A crashed job is picked up when its lock ends."""

import logging
import threading
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
from psycopg import Connection
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.db import transaction

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 4
LOCK_SECONDS = 150
WORKER_HEADER = "X-Worker-Key"

Handler = Callable[[dict[str, Any]], None]
OnFinished = Callable[[Connection, dict[str, Any], Exception | None], None]
_wake = threading.Event()


class PermanentError(Exception):
    """Retrying will not help."""


def enqueue(db: Connection, kind: str, claim_id: UUID | str | None, **payload: Any) -> None:
    db.execute(
        "insert into jobs (kind, claim_id, payload) values (%s, %s, %s)",
        (kind, claim_id, Jsonb(payload)),
    )


def cancel_open(db: Connection, claim_id: UUID | str) -> None:
    db.execute(
        "delete from jobs where claim_id = %s and status in ('queued', 'running')", (claim_id,)
    )


def _take() -> dict[str, Any] | None:
    """Lock the next due job, including one whose worker stopped responding."""
    with transaction() as db:
        return db.execute(
            """
            update jobs set status = 'running', attempts = attempts + 1,
                locked_until = now() + make_interval(secs => %s)
            where id = (
                select id from jobs
                where (status = 'queued' and run_after <= now())
                   or (status = 'running' and locked_until < now())
                order by run_after, id
                for update skip locked limit 1
            )
            returning *
            """,
            (LOCK_SECONDS,),
        ).fetchone()


def extend_lock(job: dict[str, Any]) -> None:
    with transaction() as db:
        db.execute(
            "update jobs set locked_until = now() + make_interval(secs => %s)"
            " where id = %s and attempts = %s",
            (LOCK_SECONDS, job["id"], job["attempts"]),
        )


def _finish(job: dict[str, Any], error: Exception | None, on_finished: OnFinished) -> None:
    """Store the outcome and start the next step in one transaction."""
    final = error is None or isinstance(error, PermanentError) or job["attempts"] >= MAX_ATTEMPTS
    status = "done" if error is None else "dead" if final else "queued"
    delay = 0 if final else 2 ** job["attempts"]
    message = f"{type(error).__name__}: {error}"[:500] if error else None
    with transaction() as db:
        row = db.execute(
            """
            update jobs set status = %s, last_error = %s, locked_until = null,
                run_after = now() + make_interval(secs => %s),
                finished_at = case when %s then now() end
            where id = %s and attempts = %s and status = 'running' returning id
            """,
            (status, message, delay, final, job["id"], job["attempts"]),
        ).fetchone()
        if final and row:
            on_finished(db, job, error)


def run_next(handlers: dict[str, Handler], on_finished: OnFinished) -> bool:
    """Run one job. Returns False when nothing is due."""
    job = _take()
    if job is None:
        return False
    error: Exception | None = None
    started = time.monotonic()
    try:
        if job["attempts"] > MAX_ATTEMPTS:
            raise PermanentError(job["last_error"] or "The worker stopped too many times")
        handlers[job["kind"]](job)
    except Exception as caught:
        error = caught
        logger.warning("Job %s %s failed: %r", job["id"], job["kind"], caught)
    if job["claim_id"] and error is None:
        record_timing(job["claim_id"], job["kind"], started)
    _finish(job, error, on_finished)
    return True


def record_timing(claim_id: UUID | str, step: str, started: float) -> None:
    elapsed = int((time.monotonic() - started) * 1000)
    with transaction() as db:
        db.execute(
            "insert into step_timings (claim_id, step, duration_ms)"
            " select id, %s, %s from claims where id = %s",
            (step, elapsed, claim_id),
        )


def has_due_jobs(db: Connection, claim_id: UUID | str | None = None) -> bool:
    row = db.execute(
        """
        select exists (
            select 1 from jobs
            where (%(claim)s::uuid is null or claim_id = %(claim)s::uuid)
              and ((status = 'queued' and run_after <= now())
                or (status = 'running' and locked_until < now()))
        ) as due
        """,
        {"claim": claim_id},
    ).fetchone()
    return bool(row and row["due"])


def wake_workers(count: int = 1) -> None:
    """Start processing now, in this process or through the worker URL."""
    settings = get_settings()
    if settings.worker_mode == "thread":
        _wake.set()
    elif settings.worker_mode == "http":
        for _ in range(count):
            _call_worker()


def _call_worker() -> None:
    settings = get_settings()
    headers = {WORKER_HEADER: settings.app_secret.get_secret_value()}
    try:
        # The worker keeps running after this short wait ends.
        httpx.post(
            f"{settings.public_url}/api/internal/work",
            headers=headers,
            timeout=httpx.Timeout(5.0, read=0.3),
        )
    except httpx.ReadTimeout:
        pass
    except httpx.HTTPError as error:
        logger.warning("Could not start a worker: %r", error)


def wait_for_work(seconds: float) -> None:
    _wake.wait(seconds)
    _wake.clear()
