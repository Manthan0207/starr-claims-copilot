"""Test hook for automated evaluation. Its request and response shapes are fixed."""

from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import AnyHttpUrl, BaseModel, Field

from app.config import get_settings
from app.db import transaction
from app.services import jobs, pipeline
from app.services.serialise import plain

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


HOOK = "evaluation hook"


class HookClaim(BaseModel):
    claim_id: str = Field(min_length=1, max_length=100, pattern=r"^[^\x00]+$")
    policy_number: str = Field(min_length=1, max_length=40, pattern=r"^[^\x00]+$")
    files: list[AnyHttpUrl] = Field(min_length=1, max_length=40)
    network: bool | None = None


def _base_url(request: Request) -> str:
    if base_url := get_settings().base_url:
        return base_url
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.url.netloc)
    return f"{scheme}://{host}"


@router.post("/claims", status_code=202)
def submit(body: HookClaim, request: Request) -> dict[str, str]:
    files = [
        {
            "name": unquote(urlsplit(str(url)).path).replace("\0", "").rsplit("/", 1)[-1][:200]
            or "file",
            "url": str(url),
        }
        for url in body.files
    ]
    policy_number = body.policy_number.strip().upper()
    with transaction() as db:
        # This hook has no login, so it cannot open officers' uploads or replace decided claims.
        existing = db.execute(
            "select id, source, status, policy_number from claims where claim_ref = %s for update",
            (body.claim_id,),
        ).fetchone()
        if existing and existing["source"] == "upload":
            raise HTTPException(409, "This claim number is already used by an uploaded claim")
        if existing and existing["status"] == "decided":
            # A claim number alone must not open another member's result.
            if existing["policy_number"] != policy_number:
                raise HTTPException(409, "This claim number is already used for another policy")
            return _status_link(request, existing["id"])
        today = db.execute(
            "select count(*) as n from audit_log where action = 'claim_received'"
            " and actor = %s and created_at > now() - interval '1 day'",
            (HOOK,),
        ).fetchone()
        if today["n"] >= get_settings().eval_hook_daily_limit:
            raise HTTPException(429, "Daily limit reached. Please try again tomorrow")
        claim_id = pipeline.submit_claim(
            db,
            claim_ref=body.claim_id,
            policy_number=policy_number,
            source="hook",
            files=files,
            network=body.network,
            actor=HOOK,
        )
    jobs.wake_workers(3)
    return _status_link(request, claim_id)


def _status_link(request: Request, claim_id: UUID) -> dict[str, str]:
    return {"status_url": f"{_base_url(request)}/api/eval/claims/{claim_id}"}


@router.get("/claims/{claim_id}")
def status(claim_id: UUID) -> dict[str, Any]:
    with transaction() as db:
        claim = db.execute(
            "select c.status, c.record, a.result, a.signals from claims c"
            " left join adjudications a on a.claim_id = c.id and a.is_current where c.id = %s",
            (claim_id,),
        ).fetchone()
        if claim is None:
            raise HTTPException(404, "Claim not found")
        due = jobs.has_due_jobs(db, claim_id)
    if due:
        # Restart work that a stopped worker left behind.
        jobs.wake_workers()
    # The hook has no "decided" state: an officer's decision still means ready.
    shown = "ready" if claim["status"] == "decided" else claim["status"]
    return {"status": shown, "result": _result(claim) if shown == "ready" else None}


def _result(claim: dict[str, Any]) -> dict[str, Any]:
    result, fields = claim["result"], claim["record"]["fields"]

    def value(name: str) -> str | None:
        return fields[name]["value"] if name in fields else None

    return {
        "decision": result["decision"],
        "payable_amount": result["payable_amount"],
        "claim_type": result["claim_type"],
        "fields": {
            "patient_name": value("patient_name"),
            "admission_date": value("admission_date"),
            "discharge_date": value("discharge_date"),
            "diagnosis": value("diagnosis"),
            "total_billed": plain(result["total_billed"]),
        },
        "fraud_flags": pipeline.flags_of(claim["signals"]),
    }
