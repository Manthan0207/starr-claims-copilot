"""Policy terms and dated rule versions."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.rules.models import Plan


@dataclass(frozen=True)
class PlanTerms:
    cataract_limit: int
    # Fixed daily room limits. None means a percentage of the sum insured applies.
    room_limit: int | None
    icu_limit: int | None
    copay_percent: int
    copay_from_age: int

    def daily_limit(self, sum_insured: int, is_icu: bool) -> Decimal:
        fixed = self.icu_limit if is_icu else self.room_limit
        if fixed is not None:
            return Decimal(fixed)
        percent = Decimal(2 if is_icu else 1)
        return Decimal(sum_insured) * percent / 100

    def member_copay(self, age: int) -> int:
        return self.copay_percent if age >= self.copay_from_age else 0


PLAN_TERMS: dict[Plan, PlanTerms] = {
    Plan.SMART: PlanTerms(40_000, None, None, copay_percent=10, copay_from_age=61),
    Plan.FAMILY: PlanTerms(35_000, 6_000, 12_000, copay_percent=0, copay_from_age=0),
    Plan.SENIOR: PlanTerms(30_000, 5_000, 10_000, copay_percent=20, copay_from_age=0),
}


@dataclass(frozen=True)
class RuleSet:
    version: str
    effective_from: date
    daycare: bool
    non_network_copay: int
    copay_cap: int


# Ordered by start date. Add a new entry for a new policy year; never edit an old one.
RULESETS: tuple[RuleSet, ...] = (
    RuleSet("2026.1", date.min, daycare=False, non_network_copay=0, copay_cap=100),
    RuleSet("2027.1", date(2027, 1, 1), daycare=True, non_network_copay=15, copay_cap=30),
)


def ruleset_for(admission: date) -> RuleSet:
    """Pick the version by admission date, never by processing date."""
    return max(
        (r for r in RULESETS if r.effective_from <= admission),
        key=lambda r: r.effective_from,
    )


def uses_network(version: str) -> bool:
    """Tell whether a rule version needs the hospital's network status."""
    return any(r.version == version and r.non_network_copay > 0 for r in RULESETS)
