"""Inputs and outputs of the rules engine."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum


class Plan(StrEnum):
    SMART = "SMART"
    FAMILY = "FAMILY"
    SENIOR = "SENIOR"


class ClaimType(StrEnum):
    INPATIENT = "inpatient"
    DAYCARE = "daycare"


class Decision(StrEnum):
    APPROVE = "approve"
    PARTIAL = "partial"
    REJECT = "reject"
    QUERY = "query"


@dataclass(frozen=True)
class Policy:
    policy_number: str
    plan: Plan
    member_name: str
    age: int
    gender: str
    date_of_birth: date
    sum_insured: int
    first_policy_start: date


@dataclass(frozen=True)
class BillLine:
    description: str
    amount: Decimal


@dataclass(frozen=True)
class RoomStay:
    rate_per_day: Decimal
    days: int
    is_icu: bool = False


@dataclass(frozen=True)
class ClaimFacts:
    admission_date: date
    discharge_date: date | None
    diagnosis: str
    procedure: str
    lines: tuple[BillLine, ...]
    room: RoomStay | None = None
    discharge_text: str = ""
    # None means the network status is not known yet.
    network: bool | None = None


@dataclass(frozen=True)
class LineResult:
    description: str
    category: str
    billed: Decimal
    payable: int
    reason: str
    clause: str


@dataclass(frozen=True)
class Step:
    """A deduction applied to the claim as a whole."""

    code: str
    clause: str
    before: int
    after: int
    reason: str


@dataclass(frozen=True)
class Adjudication:
    ruleset_version: str
    claim_type: ClaimType
    decision: Decision
    payable_amount: int
    total_billed: Decimal
    lines: tuple[LineResult, ...]
    steps: tuple[Step, ...]
    clauses: tuple[str, ...]
    reason: str
    copay_percent: int
    notes: tuple[str, ...] = field(default=())
