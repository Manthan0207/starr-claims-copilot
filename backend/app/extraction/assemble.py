"""Combines page readings into one claim and records where each value came from."""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.extraction.models import BillItem, Box, DocType, PageData
from app.fraud.names import same_person
from app.rules.categories import is_room
from app.rules.engine import plural
from app.rules.models import BillLine, ClaimFacts, Policy, RoomStay


@dataclass(frozen=True)
class PageReading:
    page_id: str
    data: PageData
    document_id: str = ""


@dataclass(frozen=True)
class Resolved:
    """A claim-level value with its source page."""

    value: str
    page_id: str | None
    box: Box | None
    confidence: float
    note: str = ""


@dataclass(frozen=True)
class ClaimLine:
    item: BillItem
    page_id: str


@dataclass(frozen=True)
class AssembledClaim:
    fields: dict[str, Resolved]
    lines: tuple[ClaimLine, ...]
    printed_total: Decimal | None
    bills: tuple[PageReading, ...]
    readings: tuple[PageReading, ...]
    missing: tuple[str, ...] = field(default=())

    def get(self, name: str) -> str | None:
        found = self.fields.get(name)
        return found.value if found else None

    @property
    def total_billed(self) -> Decimal:
        return sum((line.item.amount for line in self.lines), Decimal(0))


def bill_key(reading: PageReading) -> str:
    """Identify a bill by hospital and number, ignoring spacing and case."""
    data = reading.data
    number = re.sub(r"[^A-Z0-9]", "", (data.get("bill_number") or "").upper())
    hospital = re.sub(r"[^a-z]", "", (data.get("hospital") or "").lower())
    return f"{hospital[:12]}|{number}" if number else ""


def content_key(reading: PageReading) -> str:
    """Identify a bill by its dates and amounts, so a changed bill number is still caught."""
    data = reading.data
    if len(data.items) < 3:
        return ""
    amounts = ",".join(str(int(item.amount)) for item in data.items)
    dates = f"{data.get('admission_date')}|{data.get('discharge_date')}"
    return hashlib.sha256(f"{dates}|{amounts}".encode()).hexdigest()[:32]


def shows_stay(data: PageData) -> bool:
    return data.day("admission_date") is not None or data.day("discharge_date") is not None


def bills_without_stay(bills: Sequence[PageReading]) -> list[PageReading]:
    """Find bills that do not show a hospital stay, such as a restaurant bill."""
    dated = [bill for bill in bills if shows_stay(bill.data)]
    numbers = {bill_key(bill) for bill in dated} - {""}
    documents = {bill.document_id for bill in dated} - {""}

    def continues(bill: PageReading) -> bool:
        # The second page of a bill often has no dates.
        key = bill_key(bill)
        return key in numbers if key else bill.document_id in documents

    return [bill for bill in bills if not shows_stay(bill.data) and not continues(bill)]


def _confidence(reading: PageReading) -> float:
    scores = [f.confidence for f in reading.data.fields.values()]
    return len(reading.data.items) + (sum(scores) / len(scores) if scores else 0)


def _distinct_bills(bills: Sequence[PageReading]) -> list[PageReading]:
    """Drop repeated copies of the same bill, keeping the clearest one."""
    kept: list[PageReading] = []
    for bill in sorted(bills, key=_confidence, reverse=True):
        keys = {bill_key(bill), content_key(bill)} - {""}
        seen = {key for other in kept for key in (bill_key(other), content_key(other))}
        if not keys & seen:
            kept.append(bill)
    order = {reading.page_id: index for index, reading in enumerate(bills)}
    return sorted(kept, key=lambda reading: order[reading.page_id])


def _first(readings: Sequence[PageReading], name: str) -> Resolved | None:
    for reading in readings:
        if found := reading.data.fields.get(name):
            return Resolved(found.value, reading.page_id, found.box, found.confidence)
    return None


def assemble(readings: Sequence[PageReading], policy: Policy | None) -> AssembledClaim:
    by_type = {kind: [r for r in readings if r.data.doc_type is kind] for kind in DocType}
    bills = _distinct_bills(by_type[DocType.BILL])
    discharges = by_type[DocType.DISCHARGE]
    medical_first = [*discharges, *bills]
    known = [reading for reading in readings if reading.data.doc_type is not DocType.OTHER]
    everything = [*bills, *discharges, *by_type[DocType.ID_CARD], *known]

    fields: dict[str, Resolved] = {}
    sources = {
        "admission_date": medical_first,
        "discharge_date": medical_first,
        "diagnosis": discharges,
        "diagnosis_code": discharges,
        "procedure": discharges,
        "daycare_text": discharges,
        "hospital": [*bills, *discharges],
        "bill_number": bills,
        "bill_date": bills,
        "room_type": bills,
        "room_rate": bills,
        "room_days": bills,
        "age": medical_first,
        "sex": medical_first,
        "policy_number": [*by_type[DocType.ID_CARD], *bills],
        "patient_name": everything,
    }
    for name, candidates in sources.items():
        if found := _first(candidates, name):
            fields[name] = found

    if policy:
        fields["patient_name"] = _member_name(everything, policy, fields.get("patient_name"))
    lines = tuple(ClaimLine(item, bill.page_id) for bill in bills for item in bill.data.items)
    _repair_discharge_date(fields, lines)
    totals = [t for bill in bills if (t := bill.data.number("total")) is not None]
    needed = ("patient_name", "admission_date", "discharge_date", "diagnosis")
    missing = [name for name in needed if name not in fields]
    if not lines:
        missing.append("bill lines")
    return AssembledClaim(
        fields=fields,
        lines=lines,
        printed_total=sum(totals, Decimal(0)) if totals else None,
        bills=tuple(bills),
        readings=tuple(readings),
        missing=tuple(missing),
    )


def _member_name(
    readings: Sequence[PageReading], policy: Policy, fallback: Resolved | None
) -> Resolved:
    """Prefer the core system spelling when a document shows the same person."""
    for reading in readings:
        found = reading.data.fields.get("patient_name")
        if found and same_person(found.value, policy.member_name, loose=found.source == "model"):
            return Resolved(policy.member_name, reading.page_id, found.box, found.confidence)
    if fallback:
        return fallback
    return Resolved(policy.member_name, None, None, 0.5, "Taken from the core system")


def _repair_discharge_date(fields: dict[str, Resolved], lines: Sequence[ClaimLine]) -> None:
    """Estimate the discharge date from billed room days when the printed one is impossible."""
    admitted, discharged = fields.get("admission_date"), fields.get("discharge_date")
    if not (admitted and discharged and lines) or discharged.value >= admitted.value:
        return
    room = fields.get("room_days")
    if not room and any(is_room(line.item.description) for line in lines):
        return
    # A bill without a room means the patient left on the same day.
    days = int(Decimal(room.value)) if room else 0
    estimate = date.fromisoformat(admitted.value) + timedelta(days=days)
    note = f"Printed as {discharged.value}; estimated from {plural(days, 'billed room day')}"
    fields["printed_discharge_date"] = discharged
    fields["discharge_date"] = Resolved(
        estimate.isoformat(), discharged.page_id, discharged.box, 0.5, note
    )


def to_facts(claim: AssembledClaim, network: bool | None) -> ClaimFacts:
    """Convert to rules engine input. Raises KeyError when a required date is missing."""
    admitted = date.fromisoformat(claim.fields["admission_date"].value)
    discharged = claim.get("discharge_date")
    rate, days = claim.get("room_rate"), claim.get("room_days")
    discharge_date = date.fromisoformat(discharged) if discharged else None
    if not days and discharge_date:
        days = str(max((discharge_date - admitted).days, 1))
    days = str(max(int(Decimal(days)), 1)) if days else None
    room_lines = [line.item for line in claim.lines if is_room(line.item.description)]
    if not rate and days:
        rate = str(sum(i.amount for i in room_lines) / int(days)) if room_lines else None
    room = None
    if rate and days and Decimal(rate) > 0:
        # Without a printed room type, the ICU limit needs every room line to say ICU.
        only_icu = room_lines and all("icu" in item.description.lower() for item in room_lines)
        kind = (claim.get("room_type") or ("icu" if only_icu else "")).lower()
        room = RoomStay(Decimal(rate), int(days), is_icu="icu" in kind or "intensive" in kind)
    code = claim.get("diagnosis_code")
    return ClaimFacts(
        admission_date=admitted,
        discharge_date=discharge_date,
        diagnosis=f"{claim.get('diagnosis') or ''}{f' ({code})' if code else ''}",
        procedure=claim.get("procedure") or "",
        lines=tuple(BillLine(line.item.description, line.item.amount) for line in claim.lines),
        room=room,
        discharge_text=claim.get("daycare_text") or "",
        network=network,
    )
