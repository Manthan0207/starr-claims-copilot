"""Moves a claim from files to a recommended decision."""

import hashlib
import math
import time
from dataclasses import asdict
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.db import transaction
from app.extraction import ocr
from app.extraction.assemble import (
    AssembledClaim,
    PageReading,
    assemble,
    bill_key,
    bills_without_stay,
    content_key,
    to_facts,
)
from app.extraction.models import DocType, PageData
from app.extraction.parse import parse_page, problems
from app.fraud.signals import FraudFlag, Signal, find_signals
from app.llm.clauses import explain, rule_citations
from app.llm.gemini import Image, ModelUnavailableError, is_enabled
from app.llm.second_look import merge, read_with_model
from app.policies.library import clauses_for
from app.rules.engine import adjudicate, claim_type_for, plural
from app.rules.models import ClaimType, Decision, Policy
from app.rules.rulesets import RuleSet, ruleset_for
from app.services import audit, hospitals, jobs
from app.services.core_link import cached_policy, push_decision, refresh_policy
from app.services.fetch import download
from app.services.jobs import PausedError, PermanentError, RetryLaterError
from app.services.serialise import page_from_json, page_to_json, plain, policy_from_json
from app.services.storage import get_storage

READER_VERSION = "3"
GATHER_JOBS = ("read_document", "fetch_policy")
# The model was needed but did not answer, so this reading is used once and not saved for reuse.
UNCONFIRMED = "ocr-unconfirmed"
MAX_CLAIM_PAGES = 120
MAX_CLAIM_BYTES = 100 * 1024 * 1024
MAX_RETRY_WAIT = 20


class ClaimExistsError(Exception):
    """The claim number is in use and that claim must not be replaced."""


def submit_claim(
    db: Connection,
    *,
    claim_ref: str,
    policy_number: str,
    source: str,
    files: list[dict[str, str]],
    network: bool | None,
    actor: str = audit.SYSTEM,
    replace: bool = True,
) -> UUID:
    """Queue a claim. Sending it again processes it from the start, unless it is decided."""
    claim = db.execute(
        """
        insert into claims (claim_ref, policy_number, source, network, network_source)
        values (%s, %s, %s, %s, %s)
        on conflict (claim_ref) do update set policy_number = excluded.policy_number,
            network = excluded.network, network_source = excluded.network_source,
            status = 'queued', error = null, started_at = null, ready_at = null, decided_at = null
        where %s and claims.status <> 'decided'
        returning id
        """,
        (
            claim_ref,
            policy_number,
            source,
            network,
            None if network is None else source,
            replace,
        ),
    ).fetchone()
    if claim is None:
        raise ClaimExistsError(claim_ref)
    claim_id = claim["id"]
    jobs.cancel_open(db, claim_id)
    db.execute("delete from bill_keys where claim_id = %s", (claim_id,))
    db.execute("delete from documents where claim_id = %s", (claim_id,))
    db.execute("update adjudications set is_current = false where claim_id = %s", (claim_id,))
    for position, file in enumerate(files, start=1):
        document = db.execute(
            "insert into documents (claim_id, position, file_name, source_url, storage_path)"
            " values (%s, %s, %s, %s, %s) returning id",
            (claim_id, position, file["name"], file.get("url"), file.get("path")),
        ).fetchone()
        jobs.enqueue(db, "read_document", claim_id, document_id=str(document["id"]))
    jobs.enqueue(db, "fetch_policy", claim_id, policy_number=policy_number)
    audit.record(db, "claim_received", claim_id=claim_id, actor=actor, files=len(files))
    return claim_id


def read_document(job: dict[str, Any]) -> None:
    document_id, claim_id = job["payload"]["document_id"], job["claim_id"]
    with transaction() as db:
        document = db.execute("select * from documents where id = %s", (document_id,)).fetchone()
        db.execute(
            "update claims set status = 'processing', started_at = coalesce(started_at, now())"
            " where id = %s and status = 'queued'",
            (claim_id,),
        )
        done = {
            row["number"]
            for row in db.execute("select number from pages where document_id = %s", (document_id,))
        }
    if document is None:
        return
    saved = document["storage_path"]
    content = get_storage().load(saved) if saved else download(document["source_url"])
    digest = hashlib.sha256(content).hexdigest()
    try:
        images = ocr.load_pages(content)
    except ocr.UnreadableFileError as error:
        raise PermanentError(str(error)) from error
    _check_claim_size(claim_id, document_id, len(images), len(content))
    if not saved:
        _save_original(document, content)
    has_read = False
    for number, image in enumerate(images, start=1):
        if number in done:
            continue
        if has_read and time.monotonic() > job.get("stop_at", math.inf):
            raise PausedError("Continues in the next worker")
        _read_page(document, digest, number, image)
        jobs.extend_lock(job)
        has_read = True
    with transaction() as db:
        db.execute(
            "update documents set status = 'ready', sha256 = %s where id = %s",
            (digest, document_id),
        )


def _check_claim_size(claim_id: UUID, document_id: str, pages: int, size: int) -> None:
    """Stop one claim from using up the storage or the reading time."""
    with transaction() as db:
        others = db.execute(
            "select (select count(*) from pages where claim_id = %(claim)s"
            "   and document_id <> %(document)s) as pages,"
            " (select coalesce(sum(size_bytes), 0) from documents where claim_id = %(claim)s"
            "   and id <> %(document)s) as size",
            {"claim": claim_id, "document": document_id},
        ).fetchone()
        db.execute("update documents set size_bytes = %s where id = %s", (size, document_id))
    if others["pages"] + pages > MAX_CLAIM_PAGES:
        raise PermanentError(f"The claim has more than {MAX_CLAIM_PAGES} pages")
    if others["size"] + size > MAX_CLAIM_BYTES:
        raise PermanentError("The files of this claim are larger than 100 MB together")


def _save_original(document: dict[str, Any], content: bytes) -> None:
    path = f"{document['claim_id']}/{document['id']}/original"
    get_storage().save(path, content, "application/octet-stream")
    with transaction() as db:
        db.execute("update documents set storage_path = %s where id = %s", (path, document["id"]))


def _read_page(document: dict[str, Any], digest: str, number: int, image) -> None:
    started = time.monotonic()
    jpeg = ocr.to_jpeg(image)
    with transaction() as db:
        cached = db.execute(
            "select payload from page_cache where sha256 = %s and number = %s"
            " and reader_version = %s",
            (digest, number, READER_VERSION),
        ).fetchone()
    if cached:
        payload = cached["payload"]
    else:
        data, reader = read_image(image, jpeg, str(document["claim_id"]))
        payload = {"data": page_to_json(data), "reader": reader, "issues": problems(data)}
    page_id = uuid4()
    path = f"{document['claim_id']}/{document['id']}/page-{number}-{page_id.hex[:8]}.jpg"
    get_storage().save(path, jpeg, "image/jpeg")
    elapsed = int((time.monotonic() - started) * 1000)
    with transaction() as db:
        if payload["reader"] != UNCONFIRMED:
            db.execute(
                "insert into page_cache (sha256, number, reader_version, payload)"
                " values (%s, %s, %s, %s) on conflict do nothing",
                (digest, number, READER_VERSION, Jsonb(payload)),
            )
        db.execute(
            "insert into pages (id, document_id, claim_id, number, image_path, doc_type, data,"
            " reader, issues, duration_ms) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " on conflict (document_id, number) do nothing",
            (
                page_id,
                document["id"],
                document["claim_id"],
                number,
                path,
                payload["data"]["doc_type"],
                Jsonb(payload["data"]),
                payload["reader"],
                Jsonb(payload["issues"]),
                elapsed,
            ),
        )


def read_image(image, jpeg: bytes, claim_id: str | None) -> tuple[PageData, str]:
    """Read once quickly, then look harder only at pages with problems."""
    best = parse_page(ocr.read_page(image))
    if not problems(best):
        return best, "ocr"
    if best.doc_type is not DocType.OTHER:
        again = parse_page(ocr.read_page(image, detailed=True))
        if len(problems(again)) < len(problems(best)):
            best = again
        if not problems(best):
            return best, "ocr-detailed"
    fallback = "ocr-detailed"
    if is_enabled():
        try:
            return merge(best, read_with_model(Image(jpeg), claim_id)), "ocr+model"
        except ModelUnavailableError:
            fallback = UNCONFIRMED
    if best.doc_type is DocType.OTHER:
        # Without the model, a sideways photo can still be read by turning it.
        for rotation in (90, 180, 270):
            turned = parse_page(ocr.read_page(image, rotation=rotation))
            if turned.doc_type is not DocType.OTHER:
                return turned, fallback
    return best, fallback


def fetch_policy(job: dict[str, Any]) -> None:
    refresh_policy(job["payload"]["policy_number"])


def load_readings(db: Connection, claim_id: UUID | str) -> list[PageReading]:
    rows = db.execute(
        "select p.id, p.document_id, p.data from pages p join documents d on d.id = p.document_id"
        " where p.claim_id = %s order by d.position, p.number",
        (claim_id,),
    )
    return [
        PageReading(str(row["id"]), page_from_json(row["data"]), str(row["document_id"]))
        for row in rows
    ]


def _find_duplicates(
    db: Connection, claim: dict[str, Any], assembled: AssembledClaim
) -> tuple[dict[str, str], list[UUID]]:
    """Compare bills with other claims. Also return later claims that reuse these bills."""
    earlier: dict[str, str] = {}
    later: set[UUID] = set()
    db.execute("delete from bill_keys where claim_id = %s", (claim["id"],))
    for bill in assembled.bills:
        keys = [key for key in (bill_key(bill), content_key(bill)) if key]
        for key in keys:
            db.execute(
                "insert into bill_keys (claim_id, page_id, key) values (%s, %s, %s)"
                " on conflict do nothing",
                (claim["id"], bill.page_id, key),
            )
        matches = db.execute(
            "select distinct c.id, c.claim_ref, c.received_at, c.status from bill_keys k"
            " join claims c on c.id = k.claim_id"
            " where k.key = any(%s) and c.id <> %s order by c.received_at",
            (keys, claim["id"]),
        ).fetchall()
        for match in matches:
            if (match["received_at"], match["id"]) < (claim["received_at"], claim["id"]):
                earlier.setdefault(bill.page_id, match["claim_ref"])
            elif match["status"] == "ready":
                later.add(match["id"])
    return earlier, list(later)


def _manual_result(reason: str, assembled: AssembledClaim) -> dict[str, Any]:
    """Send a claim to an officer when the rules cannot run."""
    admitted = assembled.get("admission_date")
    rules = ruleset_for(date.fromisoformat(admitted) if admitted else date.today())
    claim_type = ClaimType.INPATIENT
    if admitted:
        claim_type = claim_type_for(to_facts(assembled, network=None), rules)
    return {
        "ruleset_version": rules.version,
        "claim_type": claim_type.value,
        "decision": Decision.QUERY.value,
        "payable_amount": 0,
        "total_billed": plain(assembled.total_billed),
        "lines": [],
        "steps": [],
        "clauses": [],
        "reason": reason,
        "copay_percent": 0,
        "notes": [],
    }


def evaluate(
    assembled: AssembledClaim,
    policy: Policy | None,
    network: bool | None,
    signals: list[Signal],
    unreadable: list[str],
    rules: RuleSet | None = None,
) -> dict[str, Any]:
    """Run the rules and return a JSON-ready result."""
    if policy is None:
        return _manual_result(
            "Policy was not found in the core system. Check the policy number", assembled
        )
    found = {reading.data.doc_type for reading in assembled.readings}
    blocking = [name for name in assembled.missing if name in ("admission_date", "bill lines")]
    if blocking:
        result = _manual_result(_blocking_reason(blocking, found), assembled)
        result["notes"] = _missing_documents(found) + _page_notes(assembled)
        return result
    reasons = [signal.reason for signal in signals]
    if DocType.DISCHARGE not in found:
        reasons.append(
            "No discharge summary was found, so the diagnosis and waiting periods"
            " cannot be checked (clause 7.1)"
        )
    if bills_without_stay(assembled.bills):
        reasons.append(
            "A bill shows no admission or discharge date, so it may not be a hospital bill"
            " for this stay (clause 7.1)"
        )
    reasons += [f"File {name} could not be read (clause 7.2)" for name in unreadable]
    result = plain(asdict(adjudicate(policy, to_facts(assembled, network), tuple(reasons), rules)))
    other_gaps = [name for name in assembled.missing if name not in blocking]
    if other_gaps:
        shown = ", ".join(name.replace("_", " ") for name in other_gaps)
        result["notes"].append(f"Not found in the documents: {shown}")
    result["notes"] += _missing_documents(found) + _page_notes(assembled)
    return result


def _blocking_reason(blocking: list[str], found: set[DocType]) -> str:
    """Say what is missing and what the officer can do about it."""
    if DocType.BILL not in found:
        return (
            "No hospital bill was found, so the amount cannot be calculated."
            " Add the bill to this claim (clause 7.1)"
        )
    if "bill lines" in blocking:
        return "The charges on the bill could not be read. Add a clearer copy of the bill"
    return "The admission date could not be read. Add a clearer copy of the bill or summary"


def _missing_documents(found: set[DocType]) -> list[str]:
    """List documents asked for in clause 7.1 that do not stop the calculation."""
    names = {DocType.ID_CARD: "member ID card", DocType.PRESCRIPTION: "prescription"}
    missing = [name for kind, name in names.items() if kind not in found]
    return [f"Not in the files (clause 7.1): {', '.join(missing)}"] if missing else []


def _page_notes(assembled: AssembledClaim) -> list[str]:
    """Tell the officer which pages could not be read with confidence."""
    unknown = 0
    notes = []
    for reading in assembled.readings:
        if reading.data.doc_type is DocType.OTHER:
            unknown += 1
            continue
        # A wrong total already has its own signal.
        issues = [i for i in problems(reading.data) if i != "total differs from lines"]
        if issues:
            notes.append(f"Check the {reading.data.doc_type} page: {', '.join(issues)}")
    if unknown:
        notes.append(
            f"{plural(unknown, 'page')} not recognised as a claim document."
            " Check that no bill was missed"
        )
    return notes


def adjudicate_claim(job: dict[str, Any]) -> None:
    run_adjudication(job["claim_id"], actor=audit.SYSTEM)


def run_adjudication(claim_id: UUID | str, actor: str) -> None:
    with transaction() as db:
        # One calculation at a time, so two claims with the same bill always see each other.
        db.execute("select pg_advisory_xact_lock(727402)")
        claim = db.execute("select * from claims where id = %s for update", (claim_id,)).fetchone()
        if claim is None or claim["status"] == "decided" or _is_gathering(db, claim_id):
            return
        row = db.execute(
            "select data from policies where policy_number = %s", (claim["policy_number"],)
        ).fetchone()
        policy = policy_from_json(row["data"]) if row else None
        readings = load_readings(db, claim_id)
        unreadable = [
            found["file_name"]
            for found in db.execute(
                "select file_name from documents where claim_id = %s and status = 'failed'",
                (claim_id,),
            )
        ]
        assembled = assemble(readings, policy)
        if claim["network"] is None and (hospital := assembled.get("hospital")):
            claim["network"] = hospitals.network_for(db, hospital)
            if claim["network"] is not None:
                db.execute(
                    "update claims set network = %s, network_source = 'hospital' where id = %s",
                    (claim["network"], claim_id),
                )
                audit.record(
                    db,
                    "network_set",
                    claim_id=claim_id,
                    after=claim["network"],
                    source=f"Known status of {hospital}",
                )
        earlier, later = _find_duplicates(db, claim, assembled)
        signals = find_signals(assembled, policy, earlier)
        result = evaluate(assembled, policy, claim["network"], signals, unreadable)
        _save_result(db, claim, assembled, signals, result, actor)
        for other in later:
            jobs.enqueue(db, "adjudicate", other)


def _save_result(
    db: Connection,
    claim: dict[str, Any],
    assembled: AssembledClaim,
    signals: list[Signal],
    result: dict[str, Any],
    actor: str,
) -> None:
    claim_id = claim["id"]
    db.execute(
        "update adjudications set is_current = false where claim_id = %s and is_current",
        (claim_id,),
    )
    saved = db.execute(
        "insert into adjudications (claim_id, ruleset_version, claim_type, decision,"
        " payable_amount, total_billed, result, signals)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s) returning id",
        (
            claim_id,
            result["ruleset_version"],
            result["claim_type"],
            result["decision"],
            result["payable_amount"],
            result["total_billed"],
            Jsonb(result),
            Jsonb([plain(asdict(signal)) for signal in signals]),
        ),
    ).fetchone()
    record = {
        "fields": {name: plain(asdict(value)) for name, value in assembled.fields.items()},
        "lines": [
            {"page_id": line.page_id, **plain(asdict(line.item))} for line in assembled.lines
        ],
        "printed_total": plain(assembled.printed_total),
        "missing": list(assembled.missing),
    }
    db.execute(
        "update claims set status = 'ready', error = null, record = %s,"
        " ready_at = coalesce(ready_at, now()) where id = %s",
        (Jsonb(record), claim_id),
    )
    audit.record(
        db,
        "claim_adjudicated",
        claim_id=claim_id,
        actor=actor,
        decision=result["decision"],
        payable_amount=result["payable_amount"],
        ruleset=result["ruleset_version"],
        claim_type=result["claim_type"],
        fraud_flags=[signal.flag.value for signal in signals],
        reason=result["reason"],
    )
    jobs.enqueue(db, "explain", claim_id, adjudication_id=str(saved["id"]))


def explain_decision(job: dict[str, Any]) -> None:
    adjudication_id = job["payload"]["adjudication_id"]
    with transaction() as db:
        row = db.execute(
            "select a.result, c.record, c.policy_number from adjudications a"
            " join claims c on c.id = a.claim_id where a.id = %s and a.is_current",
            (adjudication_id,),
        ).fetchone()
    policy = cached_policy(row["policy_number"]) if row else None
    if policy is None or not row["result"]["lines"]:
        return
    fields = row["record"]["fields"]
    names = ("diagnosis", "procedure", "admission_date", "discharge_date", "room_type", "hospital")
    facts = {name: fields[name]["value"] for name in names if name in fields}
    admission = date.fromisoformat(fields["admission_date"]["value"])
    try:
        source, items = explain(policy.plan, admission, facts, row["result"], str(job["claim_id"]))
    except ModelUnavailableError as error:
        citations = rule_citations(row["result"], clauses_for(policy.plan, admission))
        _save_explanation(adjudication_id, "rules", {"clauses": citations, "review_points": []})
        if is_enabled() and job["attempts"] < jobs.MAX_ATTEMPTS:
            raise RetryLaterError("The model did not answer") from error
        return
    _save_explanation(adjudication_id, source, items)


def _save_explanation(adjudication_id: str, source: str, items: dict[str, Any]) -> None:
    with transaction() as db:
        db.execute(
            "insert into explanations (adjudication_id, source, items) values (%s, %s, %s)"
            " on conflict (adjudication_id) do update set source = excluded.source,"
            " items = excluded.items",
            (adjudication_id, source, Jsonb(items)),
        )


HANDLERS: dict[str, jobs.Handler] = {
    "read_document": read_document,
    "fetch_policy": fetch_policy,
    "adjudicate": adjudicate_claim,
    "explain": explain_decision,
    "push_core": push_decision,
}


def after_job(db: Connection, job: dict[str, Any], error: Exception | None) -> None:
    """Start the next step, in the same transaction that closes the job."""
    kind, claim_id = job["kind"], job["claim_id"]
    if error:
        audit.record(db, "step_failed", claim_id=claim_id, step=kind, error=str(error)[:300])
    if kind in GATHER_JOBS:
        if error and kind == "read_document":
            db.execute(
                "update documents set status = 'failed', error = %s where id = %s",
                (str(error)[:300], job["payload"]["document_id"]),
            )
        if error and kind == "fetch_policy" and not isinstance(error, PermanentError):
            _fail_claim(db, claim_id, "The core system is not answering. Please retry later")
        _adjudicate_when_gathered(db, claim_id)
    elif kind == "adjudicate" and error:
        _fail_claim(db, claim_id, "The claim could not be calculated")
    elif kind == "push_core" and error:
        db.execute(
            "update core_outbox set status = 'failed', last_error = %s, updated_at = now()"
            " where decision_id = %s",
            (str(error)[:300], job["payload"]["decision_id"]),
        )


def _fail_claim(db: Connection, claim_id: UUID, message: str) -> None:
    db.execute("update claims set status = 'failed', error = %s where id = %s", (message, claim_id))


def _is_gathering(db: Connection, claim_id: UUID | str) -> bool:
    """True while pages or the policy are still being read, for example after a resubmission."""
    row = db.execute(
        "select exists (select 1 from jobs where claim_id = %s"
        " and status in ('queued', 'running') and kind = any(%s)) as found",
        (claim_id, list(GATHER_JOBS)),
    ).fetchone()
    return row["found"]


def _adjudicate_when_gathered(db: Connection, claim_id: UUID) -> None:
    # The row lock makes the last finishing job the one that sees no open jobs.
    claim = db.execute("select status from claims where id = %s for update", (claim_id,)).fetchone()
    if claim is None or claim["status"] == "failed":
        return
    waiting = db.execute(
        "select count(*) as n from jobs where claim_id = %s and status in ('queued', 'running')"
        " and kind = any(%s)",
        (claim_id, [*GATHER_JOBS, "adjudicate"]),
    ).fetchone()
    if waiting["n"] == 0:
        jobs.enqueue(db, "adjudicate", claim_id)


def run_worker(seconds: float) -> int:
    """Run due jobs until none are left or the time is used. Returns the job count."""
    deadline = time.monotonic() + seconds
    count = 0
    while time.monotonic() < deadline and jobs.run_next(HANDLERS, after_job, deadline):
        count += 1
    return count


def run_worker_with_retries(seconds: float) -> int:
    """Like run_worker, but stay for jobs that will be retried within a few seconds.

    On serverless hosting nothing else would start them.
    """
    deadline = time.monotonic() + seconds
    count = run_worker(seconds)
    while (wait := jobs.seconds_to_next()) is not None and wait <= MAX_RETRY_WAIT:
        if time.monotonic() + wait >= deadline:
            break
        time.sleep(wait + 0.1)
        count += run_worker(deadline - time.monotonic())
    return count


def flags_of(signals: list[dict[str, Any]]) -> list[str]:
    order = [flag.value for flag in FraudFlag]
    return sorted({signal["flag"] for signal in signals}, key=order.index)
