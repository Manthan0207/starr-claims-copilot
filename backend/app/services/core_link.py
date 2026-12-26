"""Connects the core client to the database: shared sessions, policy cache and outbox."""

from functools import lru_cache
from typing import Any

from psycopg.types.json import Jsonb

from app.config import get_settings
from app.core.soap import CoreClient, PolicyNotFoundError
from app.db import transaction
from app.rules.models import Policy
from app.services import audit, jobs
from app.services.jobs import PermanentError
from app.services.serialise import plain, policy_from_json, policy_to_json

MAX_CALLS = 24
MAX_SECONDS = 270
POLICY_CACHE_HOURS = 24


class DatabaseSessionStore:
    """Shares core sessions between servers and stops before the core's limits."""

    def take(self) -> str | None:
        with transaction() as db:
            row = db.execute(
                """
                update core_sessions set calls = calls + 1
                where token = (
                    select token from core_sessions
                    where calls < %s and created_at > now() - make_interval(secs => %s)
                    order by created_at desc for update skip locked limit 1
                )
                returning token
                """,
                (MAX_CALLS, MAX_SECONDS),
            ).fetchone()
        return row["token"] if row else None

    def save(self, token: str) -> None:
        with transaction() as db:
            db.execute("delete from core_sessions where created_at < now() - interval '1 hour'")
            db.execute(
                "insert into core_sessions (token) values (%s) on conflict do nothing", (token,)
            )

    def discard(self, token: str) -> None:
        with transaction() as db:
            db.execute("delete from core_sessions where token = %s", (token,))


@lru_cache
def get_core() -> CoreClient:
    settings = get_settings()
    return CoreClient(
        settings.core_url,
        settings.core_username,
        settings.core_password.get_secret_value(),
        DatabaseSessionStore(),
    )


def cached_policy(policy_number: str) -> Policy | None:
    with transaction() as db:
        row = db.execute(
            "select data from policies where policy_number = %s", (policy_number,)
        ).fetchone()
    return policy_from_json(row["data"]) if row else None


def refresh_policy(policy_number: str) -> Policy:
    """Use a recent copy, or fetch the policy from the core system."""
    with transaction() as db:
        row = db.execute(
            "select data from policies where policy_number = %s"
            " and fetched_at > now() - make_interval(hours => %s)",
            (policy_number, POLICY_CACHE_HOURS),
        ).fetchone()
    if row:
        return policy_from_json(row["data"])
    try:
        policy = get_core().get_policy(policy_number)
    except PolicyNotFoundError as error:
        raise PermanentError("Policy not found in the core system") from error
    with transaction() as db:
        db.execute(
            "insert into policies (policy_number, data) values (%s, %s) on conflict (policy_number)"
            " do update set data = excluded.data, fetched_at = now()",
            (policy_number, Jsonb(policy_to_json(policy))),
        )
    return policy


def push_decision(job: dict[str, Any]) -> None:
    """Send a decision, then read it back to confirm the core stored the same amount."""
    decision_id = job["payload"]["decision_id"]
    with transaction() as db:
        row = db.execute(
            "select o.request_id, o.status, c.claim_ref, d.decision, d.payable_amount, d.reason,"
            " not exists (select 1 from decisions n where n.claim_id = d.claim_id"
            "   and n.created_at > d.created_at) as is_latest"
            " from core_outbox o join decisions d on d.id = o.decision_id"
            " join claims c on c.id = d.claim_id where o.decision_id = %s",
            (decision_id,),
        ).fetchone()
    if row is None or row["status"] in ("confirmed", "superseded"):
        return
    if not row["is_latest"]:
        # Sending it now could replace the newer amount in the core system.
        _update(decision_id, "superseded", "", "")
        return
    core = get_core()
    sent = core.submit_decision(
        row["claim_ref"], row["decision"], row["payable_amount"], row["reason"], row["request_id"]
    )
    _update(decision_id, "sent", sent.reference_number, sent.status)
    stored = core.get_claim_status(row["claim_ref"])
    same = stored.reference_number == sent.reference_number and (
        not stored.payable_amount or round(float(stored.payable_amount)) == row["payable_amount"]
    )
    status = "confirmed" if same else "mismatch"
    _update(decision_id, status, sent.reference_number, stored.status)
    with transaction() as db:
        audit.record(
            db,
            f"core_{status}",
            claim_id=job["claim_id"],
            reference=sent.reference_number,
            core=plain(vars(stored)),
        )


def _update(decision_id: str, status: str, reference: str, core_status: str) -> None:
    with transaction() as db:
        db.execute(
            "update core_outbox set status = %s, reference_number = %s, core_status = %s,"
            " last_error = null, updated_at = now() where decision_id = %s",
            (status, reference, core_status, decision_id),
        )


def requeue_unsent() -> int:
    """Send again every decision that never got through and has no open job."""
    with transaction() as db:
        unsent = db.execute(
            "update core_outbox o set status = 'pending' where status in ('failed', 'pending')"
            " and not exists (select 1 from jobs j where j.kind = 'push_core'"
            "   and j.status in ('queued', 'running')"
            "   and j.payload->>'decision_id' = o.decision_id::text)"
            " returning decision_id, claim_id"
        ).fetchall()
        for row in unsent:
            jobs.enqueue(db, "push_core", row["claim_id"], decision_id=str(row["decision_id"]))
    return len(unsent)
