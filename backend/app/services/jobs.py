"""A durable job queue in Postgres. A crashed job is picked up when its lock ends."""

import hashlib
import hmac
import logging
import math
import random
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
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

# Steps that finish a claim run before steps that start another one.
PRIORITY = {"adjudicate": 0, "push_core": 1, "fetch_policy": 2, "read_document": 3, "explain": 4}
BULK_DELAY = 10

Handler = Callable[[dict[str, Any]], None]
OnFinished = Callable[[Connection, dict[str, Any], Exception | None], None]
_wake = threading.Event()


class PermanentError(Exception):
    """Retrying will not help."""


class RetryLaterError(Exception):
    """Try again after a longer wait, for example when a usage limit is reached."""


class PausedError(Exception):
    """The worker's time is over. Finished pages are kept and the job continues soon."""


def enqueue(db: Connection, kind: str, claim_id: UUID | str, **payload: Any) -> None:
    """Add a job. Bulk-loaded claims wait behind newly received ones."""
    db.execute(
        "insert into jobs (kind, claim_id, payload, priority) select %s, id, %s,"
        " %s + case when source = 'pack' then %s else 0 end from claims where id = %s",
        (kind, Jsonb(payload), PRIORITY[kind], BULK_DELAY, claim_id),
    )


def cancel_open(db: Connection, claim_id: UUID | str) -> None:
    """Drop unfinished reading work. Decisions on their way to the core are kept."""
    db.execute(
        "delete from jobs where claim_id = %s and status in ('queued', 'running')"
        " and kind <> 'push_core'",
        (claim_id,),
    )


def running_count() -> int:
    with transaction() as db:
        row = db.execute(
            "select count(*) as n from jobs where status = 'running' and locked_until > now()"
        ).fetchone()
    return row["n"]


def _take() -> dict[str, Any] | None:
    """Lock the next due job, including one whose worker stopped responding.

    Decisions for one claim are sent one at a time, so an older one cannot arrive last.
    """
    with transaction() as db:
        return db.execute(
            """
            update jobs set status = 'running', attempts = attempts + 1,
                locked_until = now() + make_interval(secs => %s)
            where id = (
                select id from jobs
                where ((status = 'queued' and run_after <= now())
                    or (status = 'running' and locked_until < now()))
                  and not (kind = 'push_core' and exists (
                    select 1 from jobs other where other.claim_id = jobs.claim_id
                      and other.kind = 'push_core' and other.id <> jobs.id
                      and other.status = 'running' and other.locked_until > now()))
                order by priority, id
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
    paused = isinstance(error, PausedError)
    final = not paused and (
        error is None or isinstance(error, PermanentError) or job["attempts"] >= MAX_ATTEMPTS
    )
    status = "done" if error is None else "dead" if final else "queued"
    delay = 0 if final or paused else 2 ** job["attempts"]
    if isinstance(error, RetryLaterError) and not final:
        # The random part keeps many waiting jobs from starting together.
        delay = 60 * job["attempts"] + random.randint(0, 60)
    message = f"{type(error).__name__}: {error}"[:500] if error else None
    with transaction() as db:
        # Lock the claim before the job, in the same order as a resubmission.
        db.execute("select 1 from claims where id = %s for update", (job["claim_id"],))
        row = db.execute(
            """
            update jobs set status = %s, last_error = %s, locked_until = null,
                run_after = now() + make_interval(secs => %s), attempts = attempts - %s,
                finished_at = case when %s then now() end
            where id = %s and attempts = %s and status = 'running' returning id
            """,
            (status, message, delay, int(paused), final, job["id"], job["attempts"]),
        ).fetchone()
        if final and row:
            on_finished(db, job, error)


def run_next(
    handlers: dict[str, Handler], on_finished: OnFinished, stop_at: float = math.inf
) -> bool:
    """Run one job. Returns False when nothing is due. Long jobs may pause after `stop_at`."""
    job = _take()
    if job is None:
        return False
    job["stop_at"] = stop_at
    error: Exception | None = None
    started = time.monotonic()
    try:
        if job["attempts"] > MAX_ATTEMPTS:
            raise PermanentError(job["last_error"] or "The worker stopped too many times")
        handlers[job["kind"]](job)
    except PausedError as pause:
        error = pause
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


def seconds_to_next() -> float | None:
    """Tell how long until the next waiting job may start, or None when nothing waits."""
    with transaction() as db:
        row = db.execute(
            "select extract(epoch from min(run_after) - now())::float as wait"
            " from jobs where status = 'queued'"
        ).fetchone()
    return None if row["wait"] is None else max(row["wait"], 0.0)


def wake_workers(count: int = 1) -> None:
    """Start processing now, in this process or through the worker URL."""
    settings = get_settings()
    if settings.worker_mode == "thread":
        _wake.set()
    elif settings.worker_mode == "http":
        with ThreadPoolExecutor(count) as pool:
            for _ in range(count):
                pool.submit(_call_worker)


def worker_key() -> str:
    """A key made only for worker calls, so the session secret is never sent anywhere."""
    secret = get_settings().app_secret.get_secret_value().encode()
    return hmac.new(secret, b"worker", hashlib.sha256).hexdigest()


def _call_worker() -> None:
    settings = get_settings()
    headers = {WORKER_HEADER: worker_key()}
    try:
        # The worker keeps running after this short wait ends.
        httpx.post(
            f"{settings.base_url}/api/internal/work",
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
