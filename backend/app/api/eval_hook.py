"""Test hook for automated evaluation. Its request and response shapes are fixed."""

from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, HttpUrl

from app.config import get_settings
from app.db import transaction
from app.services import jobs, pipeline
from app.services.serialise import plain

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


class HookClaim(BaseModel):
    claim_id: str = Field(min_length=1, max_length=100)
    policy_number: str = Field(min_length=1, max_length=40)
    files: list[HttpUrl] = Field(min_length=1, max_length=40)
    network: bool | None = None


def _base_url(request: Request) -> str:
    if public_url := get_settings().public_url:
        return public_url.rstrip("/")
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.url.netloc)
    return f"{scheme}://{host}"


@router.post("/claims", status_code=202)
def submit(body: HookClaim, request: Request) -> dict[str, str]:
    files = [
        {
            "name": unquote(urlsplit(str(url)).path).rsplit("/", 1)[-1][:200] or "file",
            "url": str(url),
        }
        for url in body.files
    ]
    with transaction() as db:
        claim_id = pipeline.submit_claim(
            db,
            claim_ref=body.claim_id,
            policy_number=body.policy_number.strip().upper(),
            source="hook",
            files=files,
            network=body.network,
        )
    jobs.wake_workers(3)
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
