"""Fraud and quality checks. Each signal explains itself and points to its pages."""

from dataclasses import dataclass
from enum import StrEnum

from app.extraction.assemble import AssembledClaim, PageReading
from app.extraction.models import DocType
from app.fraud.names import same_person
from app.rules.engine import age_on, money
from app.rules.models import Policy

AGE_TOLERANCE = 1


class FraudFlag(StrEnum):
    DUPLICATE_BILL = "duplicate_bill"
    IMPOSSIBLE_DATES = "impossible_dates"
    TOTAL_MISMATCH = "total_mismatch"
    NAME_AGE_MISMATCH = "name_age_mismatch"


@dataclass(frozen=True)
class Signal:
    flag: FraudFlag
    detail: str
    page_ids: tuple[str, ...]
    clause: str = "7.4"

    @property
    def reason(self) -> str:
        return f"{self.detail} (clause {self.clause})"


def _claim_papers(claim: AssembledClaim) -> list[PageReading]:
    """Leave out unrelated pages. A stray page is not proof of fraud."""
    return [r for r in claim.readings if r.data.doc_type is not DocType.OTHER]


def _dates(claim: AssembledClaim) -> list[Signal]:
    signals = []
    stays: dict[tuple[str, str], list[str]] = {}
    for reading in _claim_papers(claim):
        admitted, discharged = (
            reading.data.day("admission_date"),
            reading.data.day("discharge_date"),
        )
        if admitted and discharged:
            key = (admitted.isoformat(), discharged.isoformat())
            stays.setdefault(key, []).append(reading.page_id)
    for (admitted, discharged), pages in stays.items():
        if discharged < admitted:
            detail = f"Discharge date {discharged} is before admission date {admitted}"
            signals.append(Signal(FraudFlag.IMPOSSIBLE_DATES, detail, tuple(pages)))
    if len(stays) > 1 and not signals:
        shown = " and ".join(f"{a} to {d}" for a, d in stays)
        pages = tuple(page for group in stays.values() for page in group)
        detail = f"Documents show different stay dates: {shown}"
        signals.append(Signal(FraudFlag.IMPOSSIBLE_DATES, detail, pages))
    return signals


def _totals(claim: AssembledClaim) -> list[Signal]:
    signals = []
    for bill in claim.bills:
        printed = bill.data.number("total")
        added = sum(item.amount for item in bill.data.items)
        if printed is not None and bill.data.items and printed != added:
            detail = f"Bill total {money(printed)} does not match its line items {money(added)}"
            signals.append(Signal(FraudFlag.TOTAL_MISMATCH, detail, (bill.page_id,)))
    return signals


def _identity(claim: AssembledClaim, policy: Policy) -> list[Signal]:
    names, ages, pages = [], [], []
    for reading in _claim_papers(claim):
        problems = _identity_problems(reading, policy)
        if problems:
            pages.append(reading.page_id)
            names += [p for p in problems if not p.isdigit()]
            ages += [p for p in problems if p.isdigit()]
    if not pages:
        return []
    parts = []
    if names:
        parts.append(f"name {', '.join(sorted(set(names)))} against {policy.member_name}")
    if ages:
        parts.append(f"age {', '.join(sorted(set(ages)))} against {policy.age}")
    detail = "Documents do not match the member: " + "; ".join(parts)
    return [Signal(FraudFlag.NAME_AGE_MISMATCH, detail, tuple(pages))]


def _identity_problems(reading: PageReading, policy: Policy) -> list[str]:
    data, found = reading.data, []
    name = data.fields.get("patient_name")
    if name:
        loose = data.doc_type is DocType.PRESCRIPTION or name.source == "model"
        if not same_person(name.value, policy.member_name, loose=loose):
            found.append(name.value)
    age = data.get("age")
    if age and age.isdigit() and abs(int(age) - _expected_age(data, policy)) > AGE_TOLERANCE:
        found.append(age)
    born = data.day("date_of_birth")
    if born and abs(born.year - policy.date_of_birth.year) > AGE_TOLERANCE:
        found.append(f"date of birth {born.isoformat()}")
    return found


def _expected_age(data, policy: Policy) -> int:
    admitted = data.day("admission_date")
    actual = age_on(policy.date_of_birth, admitted) if admitted else policy.age
    # The core age is used when it is closer, because it can be a birthday ahead.
    stated = int(data.get("age") or 0)
    return min((actual, policy.age), key=lambda value: abs(value - stated))


def find_signals(
    claim: AssembledClaim, policy: Policy | None, duplicates: dict[str, str]
) -> list[Signal]:
    """`duplicates` maps a bill page to the earlier claim that already used the bill."""
    signals = [
        Signal(
            FraudFlag.DUPLICATE_BILL,
            f"Bill was already submitted with claim {earlier}",
            (page_id,),
        )
        for page_id, earlier in duplicates.items()
    ]
    signals += _dates(claim)
    signals += _totals(claim)
    if policy:
        signals += _identity(claim, policy)
    return signals
