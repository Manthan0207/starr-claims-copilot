"""Officer workbench endpoints."""

import json
import logging
import re
from collections.abc import Iterator
from datetime import date
from itertools import chain
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from psycopg import Connection
from pydantic import BaseModel, Field

from app.api.security import CurrentUser, User
from app.db import transaction
from app.llm.chat import stream_answer
from app.llm.gemini import ModelUnavailableError
from app.policies.library import clauses_for
from app.rules.rulesets import uses_network
from app.services import audit, hospitals, jobs, pipeline
from app.services.core_link import cached_policy
from app.services.serialise import policy_to_json
from app.services.storage import StorageError, get_storage

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/claims", tags=["claims"])

UPLOAD_FOLDER = "uploads"
MAX_FILES = 40
# Leaves most of the free model limit for reading claims.
QUESTIONS_PER_MINUTE = 6
BUSY = "The assistant is busy. Please try again shortly"


class NewFile(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    path: str = Field(pattern=rf"^{UPLOAD_FOLDER}/[0-9a-f]{{32}}/\d+$")


class NewClaim(BaseModel):
    claim_ref: str = Field(pattern=r"^[A-Za-z0-9_\-]{3,40}$")
    policy_number: str = Field(pattern=r"^[A-Za-z0-9]{5,20}$")
    network: bool | None = None
    files: list[NewFile] = Field(min_length=1, max_length=MAX_FILES)


class MoreFiles(BaseModel):
    files: list[NewFile] = Field(min_length=1, max_length=MAX_FILES)


class UploadRequest(BaseModel):
    count: int = Field(ge=1, le=MAX_FILES)


class NetworkChange(BaseModel):
    network: bool


class OfficerDecision(BaseModel):
    adjudication_id: UUID
    decision: Literal["approve", "partial", "reject", "query"]
    payable_amount: int = Field(ge=0)
    reason: str = Field(default="", max_length=500)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


# Groups of the queue. The values are fixed SQL and never come from a request.
_GROUPS = {
    "all": "true",
    "ready": "c.status = 'ready'",
    "flagged": "jsonb_array_length(coalesce(a.signals, '[]')) > 0",
    "reading": "c.status in ('queued', 'processing')",
    "failed": "c.status = 'failed'",
}
_MATCHING_CLAIMS = """
    from claims c
    left join policies p on p.policy_number = c.policy_number
    left join adjudications a on a.claim_id = c.id and a.is_current
    where c.status = any(%s) and (c.claim_ref ilike %s or c.policy_number ilike %s
        or p.data ->> 'member_name' ilike %s
        or c.record #>> '{fields,patient_name,value}' ilike %s
        or c.record #>> '{fields,hospital,value}' ilike %s)
"""


@router.get("")
def list_claims(
    user: CurrentUser,
    status: Annotated[Literal["open", "decided", "all"], Query()] = "open",
    group: Annotated[Literal["all", "ready", "flagged", "reading", "failed"], Query()] = "all",
    search: Annotated[str, Query(max_length=60)] = "",
    order: Annotated[Literal["newest", "oldest"], Query()] = "newest",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 10,
) -> dict[str, Any]:
    """Return one page of the queue and the number of claims in each group."""
    statuses = {
        "open": ["queued", "processing", "ready", "failed"],
        "decided": ["decided"],
        "all": ["queued", "processing", "ready", "failed", "decided"],
    }[status]
    pattern = "%" + re.sub(r"([%_\\])", r"\\\1", search) + "%"
    matching = (statuses, *[pattern] * 5)
    counts = ", ".join(f'count(*) filter (where {rule}) as "{n}"' for n, rule in _GROUPS.items())
    with transaction() as db:
        totals = db.execute(f"select {counts} {_MATCHING_CLAIMS}", matching).fetchone()
        rows = db.execute(
            f"""
            with chosen as (
                select c.id, c.received_at {_MATCHING_CLAIMS} and {_GROUPS[group]}
                order by case when %s = 'oldest' then c.received_at end, c.received_at desc, c.id
                limit %s offset %s
            )
            select c.id, c.claim_ref, c.policy_number, c.source, c.status, c.error, c.network,
                c.received_at, c.ready_at, c.decided_at,
                coalesce(c.record #>> '{{fields,patient_name,value}}', p.data ->> 'member_name')
                    as patient_name,
                c.record #>> '{{fields,diagnosis,value}}' as diagnosis,
                c.record #>> '{{fields,hospital,value}}' as hospital,
                p.data ->> 'plan' as plan,
                a.decision, a.payable_amount, a.total_billed::float as total_billed, a.claim_type,
                a.signals, d.decision as final_decision, d.payable_amount as final_amount,
                d.is_override, o.status as core_status,
                (select count(*) from documents x where x.claim_id = c.id) as documents,
                (select count(*) from documents x where x.claim_id = c.id and x.status <> 'queued')
                    as documents_done
            from chosen
            join claims c on c.id = chosen.id
            left join policies p on p.policy_number = c.policy_number
            left join adjudications a on a.claim_id = c.id and a.is_current
            left join lateral (
                select * from decisions where claim_id = c.id order by created_at desc limit 1
            ) d on c.status = 'decided'
            left join core_outbox o on o.decision_id = d.id
            order by case when %s = 'oldest' then c.received_at end, c.received_at desc, c.id
            """,
            (*matching, order, size, (page - 1) * size, order),
        ).fetchall()
    for row in rows:
        row["fraud_flags"] = pipeline.flags_of(row.pop("signals") or [])
    return {"items": rows, "total": totals[group], "counts": totals}


@router.get("/{claim_id}/next")
def next_claim(claim_id: UUID, user: CurrentUser) -> dict[str, str | None]:
    """Find the next claim to review, oldest first, starting again from the top at the end."""
    with transaction() as db:
        row = db.execute(
            "select c.id from claims c join claims here on here.id = %s"
            " where c.status = 'ready' and c.id <> here.id"
            " order by (c.received_at, c.id) < (here.received_at, here.id), c.received_at, c.id"
            " limit 1",
            (claim_id,),
        ).fetchone()
    return {"id": str(row["id"]) if row else None}


@router.post("/uploads")
def prepare_uploads(body: UploadRequest, user: CurrentUser) -> list[dict[str, str]]:
    """Give the browser links to send files straight to storage."""
    batch = uuid4().hex
    storage = get_storage()
    targets = [
        storage.upload_target(f"{UPLOAD_FOLDER}/{batch}/{index}") for index in range(body.count)
    ]
    return [{"url": target.url, "path": target.path} for target in targets]


@router.post("", status_code=202)
def create_claim(body: NewClaim, user: CurrentUser) -> dict[str, str]:
    with transaction() as db:
        claim_id = pipeline.submit_claim(
            db,
            claim_ref=body.claim_ref,
            policy_number=body.policy_number.upper(),
            source="upload",
            files=[file.model_dump() for file in body.files],
            network=body.network,
            actor=user.email,
            replace=False,
        )
    jobs.wake_workers(2)
    return {"id": str(claim_id)}


def _claim_or_404(db: Connection, claim_id: UUID, *, lock: bool = False) -> dict[str, Any]:
    query = "select * from claims where id = %s" + (" for update" if lock else "")
    claim = db.execute(query, (claim_id,)).fetchone()
    if claim is None:
        raise HTTPException(404, "Claim not found")
    return claim


@router.get("/{claim_id}")
def get_claim(claim_id: UUID, user: CurrentUser) -> dict[str, Any]:
    detail = _load_detail(claim_id)
    paths = [page["image_path"] for page in detail["pages"]]
    try:
        urls = get_storage().view_urls(paths)
    except StorageError:
        # The amounts and evidence are still useful without the page images.
        logger.exception("Page images are not available")
        urls = {}
    for page, path in zip(detail["pages"], paths, strict=True):
        page["image_url"] = urls.get(path)
        del page["image_path"]
    return detail


def _load_detail(claim_id: UUID) -> dict[str, Any]:
    with transaction() as db:
        claim = _claim_or_404(db, claim_id)
        pages = db.execute(
            "select p.id, p.number, p.doc_type, p.data, p.reader, p.issues, p.image_path,"
            " p.duration_ms, d.file_name, d.position from pages p"
            " join documents d on d.id = p.document_id"
            " where p.claim_id = %s order by d.position, p.number",
            (claim_id,),
        ).fetchall()
        documents = db.execute(
            "select id, file_name, status, error from documents where claim_id = %s"
            " order by position",
            (claim_id,),
        ).fetchall()
        adjudication = db.execute(
            "select a.id, a.result, a.signals, a.created_at, e.source as explanation_source,"
            " e.items as explanation from adjudications a"
            " left join explanations e on e.adjudication_id = a.id"
            " where a.claim_id = %s and a.is_current",
            (claim_id,),
        ).fetchone()
        decisions = db.execute(
            "select d.*, u.name as officer, o.status as core_status, o.reference_number,"
            " o.last_error from decisions d join users u on u.id = d.officer_id"
            " left join core_outbox o on o.decision_id = d.id"
            " where d.claim_id = %s order by d.created_at desc",
            (claim_id,),
        ).fetchall()
        trail = db.execute(
            "select actor, action, detail, created_at from audit_log where claim_id = %s"
            " order by id desc limit 100",
            (claim_id,),
        ).fetchall()
        due = jobs.has_due_jobs(db, claim_id)
    if due:
        jobs.wake_workers()
    policy = cached_policy(claim["policy_number"])
    clauses = {}
    admitted = ((claim["record"] or {}).get("fields", {}).get("admission_date") or {}).get("value")
    if policy and admitted:
        clauses = clauses_for(policy.plan, date.fromisoformat(admitted))
    return {
        "claim": claim,
        "policy": policy_to_json(policy) if policy else None,
        "documents": documents,
        "pages": pages,
        "adjudication": adjudication,
        "decisions": decisions,
        "audit": trail,
        "clauses": clauses,
    }


@router.put("/{claim_id}/network", status_code=204)
def set_network(claim_id: UUID, body: NetworkChange, user: CurrentUser) -> None:
    with transaction() as db:
        claim = _claim_or_404(db, claim_id, lock=True)
        if claim["status"] == "decided":
            raise HTTPException(409, "This claim is already decided")
        db.execute(
            "update claims set network = %s, network_source = 'officer' where id = %s",
            (body.network, claim_id),
        )
        hospital = ((claim["record"] or {}).get("fields") or {}).get("hospital")
        if hospital:
            hospitals.remember(db, hospital["value"], body.network, user.email)
        audit.record(
            db,
            "network_set",
            claim_id=claim_id,
            actor=user.email,
            before=claim["network"],
            after=body.network,
        )
    if claim["status"] == "ready":
        pipeline.run_adjudication(claim_id, actor=user.email)
        jobs.wake_workers()


@router.post("/{claim_id}/decision", status_code=201)
def decide(claim_id: UUID, body: OfficerDecision, user: CurrentUser) -> dict[str, Any]:
    with transaction() as db:
        claim = _claim_or_404(db, claim_id, lock=True)
        if claim["status"] not in ("ready", "decided"):
            raise HTTPException(409, "This claim is not ready for a decision")
        # A claim sent for investigation still needs its final decision.
        is_closed = claim["status"] == "decided" and _last_decision(db, claim_id) != "query"
        if is_closed and user.role != "lead":
            raise HTTPException(403, "Only a team lead can change a saved decision")
        current = db.execute(
            "select id, result from adjudications where claim_id = %s and is_current", (claim_id,)
        ).fetchone()
        if current is None or current["id"] != body.adjudication_id:
            raise HTTPException(409, "The calculation changed. Please review it again")
        result = current["result"]
        _check_decision(claim, result, body)
        is_override = (body.decision, body.payable_amount) != (
            result["decision"],
            result["payable_amount"],
        )
        reason = body.reason.strip()
        if (is_override or claim["status"] == "decided") and len(reason) < 5:
            raise HTTPException(422, "Please give a reason for changing the decision")
        decision = db.execute(
            "insert into decisions (claim_id, adjudication_id, officer_id, is_override, decision,"
            " payable_amount, reason) values (%s, %s, %s, %s, %s, %s, %s) returning id",
            (
                claim_id,
                body.adjudication_id,
                user.id,
                is_override,
                body.decision,
                body.payable_amount,
                reason or result["reason"][:500],
            ),
        ).fetchone()
        db.execute(
            "insert into core_outbox (decision_id, claim_id, request_id) values (%s, %s, %s)",
            (decision["id"], claim_id, f"{claim['claim_ref']}-{decision['id']}"),
        )
        jobs.enqueue(db, "push_core", claim_id, decision_id=str(decision["id"]))
        db.execute(
            "update claims set status = 'decided', decided_at = now() where id = %s", (claim_id,)
        )
        audit.record(
            db,
            "decision_overridden" if is_override else "decision_approved",
            claim_id=claim_id,
            actor=user.email,
            recommended=result["decision"],
            recommended_amount=result["payable_amount"],
            decision=body.decision,
            payable_amount=body.payable_amount,
            reason=reason,
        )
    jobs.wake_workers()
    return {"id": decision["id"], "is_override": is_override}


def _check_decision(claim: dict[str, Any], result: dict[str, Any], body: OfficerDecision) -> None:
    # Lines are rounded to the rupee, so the recommendation can be slightly above the bill.
    if body.payable_amount > max(result["total_billed"], result["payable_amount"]):
        raise HTTPException(422, "Payable amount cannot be more than the billed amount")
    if body.decision == "reject" and body.payable_amount != 0:
        raise HTTPException(422, "A rejected claim must have a payable amount of 0")
    if body.decision in ("approve", "partial") and body.payable_amount == 0:
        raise HTTPException(422, "Enter an amount to pay, or reject the claim")
    needs_network = claim["network"] is None and uses_network(result["ruleset_version"])
    if needs_network and body.decision in ("approve", "partial"):
        raise HTTPException(409, "Set the hospital network status before paying this claim")


@router.post("/{claim_id}/retry", status_code=202)
def retry(claim_id: UUID, user: CurrentUser) -> dict[str, str]:
    """Process a claim again from its saved files."""
    with transaction() as db:
        claim = _claim_or_404(db, claim_id, lock=True)
        if claim["status"] == "decided":
            raise HTTPException(409, "This claim is already decided")
        _process_again(db, claim, [], user)
    jobs.wake_workers(2)
    return {"id": str(claim_id)}


@router.post("/{claim_id}/files", status_code=202)
def add_files(claim_id: UUID, body: MoreFiles, user: CurrentUser) -> dict[str, str]:
    """Add documents that were missing and process the claim again."""
    with transaction() as db:
        claim = _claim_or_404(db, claim_id, lock=True)
        if claim["status"] == "decided":
            if _last_decision(db, claim_id) != "query":
                raise HTTPException(409, "This claim is already decided")
            # The missing papers have arrived, so the claim is open again.
            db.execute("update claims set status = 'ready' where id = %s", (claim_id,))
        added = [file.model_dump() for file in body.files]
        _process_again(db, claim, added, user)
        names = [file.name for file in body.files]
        audit.record(db, "files_added", claim_id=claim_id, actor=user.email, files=names)
    jobs.wake_workers(2)
    return {"id": str(claim_id)}


def _last_decision(db: Connection, claim_id: UUID) -> str | None:
    row = db.execute(
        "select decision from decisions where claim_id = %s order by created_at desc limit 1",
        (claim_id,),
    ).fetchone()
    return row["decision"] if row else None


def _process_again(
    db: Connection, claim: dict[str, Any], added: list[dict[str, str]], user: User
) -> None:
    """Queue a claim again with its saved files and any new ones."""
    files = db.execute(
        "select file_name as name, source_url as url, storage_path as path from documents"
        " where claim_id = %s order by position",
        (claim["id"],),
    ).fetchall()
    if len(files) + len(added) > MAX_FILES:
        raise HTTPException(422, f"A claim can have up to {MAX_FILES} files")
    pipeline.submit_claim(
        db,
        claim_ref=claim["claim_ref"],
        policy_number=claim["policy_number"],
        source=claim["source"],
        files=[*files, *added],
        network=claim["network"],
        actor=user.email,
    )
    db.execute(
        "update claims set network_source = %s where id = %s",
        (claim["network_source"], claim["id"]),
    )


@router.post("/{claim_id}/chat")
def chat(claim_id: UUID, body: Question, user: CurrentUser) -> StreamingResponse:
    """Send the answer in parts, one JSON object on each line."""
    detail = _load_detail(claim_id)
    if not detail["adjudication"]:
        raise HTTPException(409, "This claim is still being processed")
    with transaction() as db:
        recent = db.execute(
            "select count(*) as n from llm_calls where purpose = 'chat'"
            " and created_at > now() - interval '1 minute'"
        ).fetchone()
    if recent["n"] >= QUESTIONS_PER_MINUTE:
        raise HTTPException(429, "Many questions at once. Please try again in a minute")
    pages = [
        {
            "page_id": str(page["id"]),
            "file": page["file_name"],
            "type": page["doc_type"],
            "fields": {name: field["value"] for name, field in page["data"]["fields"].items()},
            "items": [[item["description"], item["amount"]] for item in page["data"]["items"]],
        }
        for page in detail["pages"]
    ]
    context = json.dumps(
        {
            "documents_found": sorted({page["type"] for page in pages}),
            "pages": pages,
            "policy": detail["policy"],
            "decision": detail["adjudication"]["result"],
            "fraud_signals": detail["adjudication"]["signals"],
            "policy_clauses": detail["clauses"],
        },
        default=str,
    )
    page_ids = {page["page_id"] for page in pages}
    parts = stream_answer(body.question, context, page_ids, set(detail["clauses"]), str(claim_id))
    try:
        # Waiting for the first part lets a busy model still return a normal error.
        first = next(parts)
    except ModelUnavailableError as error:
        raise HTTPException(503, BUSY) from error
    lines = _answer_lines(claim_id, body.question, user, first, parts)
    return StreamingResponse(lines, media_type="application/x-ndjson")


def _answer_lines(
    claim_id: UUID,
    question: str,
    user: User,
    first: dict[str, Any],
    parts: Iterator[dict[str, Any]],
) -> Iterator[str]:
    answer = ""
    try:
        for part in chain([first], parts):
            answer += part.get("text", "")
            yield json.dumps(part) + "\n"
    except ModelUnavailableError:
        yield json.dumps({"error": BUSY}) + "\n"
        return
    with transaction() as db:
        audit.record(
            db,
            "question_asked",
            claim_id=claim_id,
            actor=user.email,
            question=question,
            answer=answer,
        )
