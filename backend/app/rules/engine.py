"""Deterministic adjudication. No model output can change an amount here."""

import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.rules import categories as cat
from app.rules.models import (
    Adjudication,
    ClaimFacts,
    ClaimType,
    Decision,
    LineResult,
    Policy,
    RoomStay,
    Step,
)
from app.rules.rulesets import PLAN_TERMS, PlanTerms, RuleSet, ruleset_for

INITIAL_WAITING_DAYS = 30
SPECIFIC_WAITING_MONTHS = 24
# Small non-payable items alone do not turn an approval into a part payment.
APPROVE_MIN_SHARE = Decimal("0.95")


def rupees(amount: Decimal) -> int:
    return int(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def plural(number: int, name: str) -> str:
    return f"{number} {name}{'' if number == 1 else 's'}"


def money(amount: Decimal | int) -> str:
    """Format with Indian digit grouping."""
    digits = str(rupees(Decimal(amount)))
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "INR " + ",".join([*groups, tail])


def add_months(start: date, months: int) -> date:
    index = start.month - 1 + months
    year, month = start.year + index // 12, index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def age_on(date_of_birth: date, day: date) -> int:
    had_birthday = (day.month, day.day) >= (date_of_birth.month, date_of_birth.day)
    return day.year - date_of_birth.year - (0 if had_birthday else 1)


def claim_type_for(facts: ClaimFacts, rules: RuleSet) -> ClaimType:
    if not rules.daycare:
        return ClaimType.INPATIENT
    same_day = facts.discharge_date == facts.admission_date
    if same_day or cat.mentions_daycare(facts.discharge_text):
        return ClaimType.DAYCARE
    return ClaimType.INPATIENT


def waiting_period(policy: Policy, facts: ClaimFacts) -> tuple[str, str] | None:
    """Return the clause and reason when a waiting period blocks the claim."""
    start, admitted = policy.first_policy_start, facts.admission_date
    if admitted < start:
        return "3.1", f"Admission is before the policy started on {start.isoformat()}"
    if admitted < start + timedelta(days=INITIAL_WAITING_DAYS) and not cat.is_accident(
        facts.diagnosis
    ):
        return "3.1", f"Admitted within 30 days of the policy start on {start.isoformat()}"
    condition = cat.specific_waiting_condition(facts.diagnosis, facts.procedure)
    ends = add_months(start, SPECIFIC_WAITING_MONTHS)
    if condition and admitted < ends:
        return "3.2", f"24-month waiting period for {condition} ends on {ends.isoformat()}"
    return None


def not_covered(policy: Policy, facts: ClaimFacts) -> tuple[str, str, str] | None:
    """Return the step, clause and reason when nothing can be paid."""
    if waiting := waiting_period(policy, facts):
        return "waiting_period", *waiting
    if excluded := cat.excluded_treatment(facts.diagnosis, facts.procedure):
        return "exclusion", "5.2", f"{excluded.capitalize()} is excluded"
    return None


def _line_result(
    description: str,
    billed: Decimal,
    room: RoomStay | None,
    limit: Decimal,
    is_above_limit: bool,
) -> LineResult:
    category = cat.categorise(description)
    if category in cat.NON_PAYABLE:
        return LineResult(description, category, billed, 0, "Non-payable item", "5.1")
    if is_above_limit and room is not None:
        if category == cat.ROOM:
            payable = rupees(min(billed, limit * room.days))
            reason = f"Room limit {money(limit)} per day for {plural(room.days, 'day')}"
            return LineResult(description, category, billed, payable, reason, "4.1")
        if category in cat.PROPORTIONATE:
            reason = (
                f"Reduced in the ratio {money(limit)} / {money(room.rate_per_day)}"
                " because the room is above the limit"
            )
            payable = rupees(billed * limit / room.rate_per_day)
            return LineResult(description, category, billed, payable, reason, "4.2")
    reason = "Payable in full"
    if billed < 0:
        reason = "Discount given by the hospital"
    elif category == cat.OTHER:
        reason = "Payable in full; item not in the standard list, please check"
    return LineResult(description, category, billed, rupees(billed), reason, "2.1")


def _copay_shares(
    terms: PlanTerms, rules: RuleSet, policy: Policy, facts: ClaimFacts
) -> tuple[int, int]:
    """Return the policy co-pay and the non-network co-pay left under the cap."""
    member = terms.member_copay(age_on(policy.date_of_birth, facts.admission_date))
    outside = rules.non_network_copay if facts.network is False else 0
    return member, min(member + outside, rules.copay_cap) - member


def adjudicate(
    policy: Policy,
    facts: ClaimFacts,
    fraud_reasons: tuple[str, ...] = (),
    rules: RuleSet | None = None,
) -> Adjudication:
    """Calculate a claim. Pass `rules` only to compare versions in evaluations."""
    rules = rules or ruleset_for(facts.admission_date)
    terms = PLAN_TERMS[policy.plan]
    claim_type = claim_type_for(facts, rules)
    is_daycare = claim_type is ClaimType.DAYCARE
    billed = sum((line.amount for line in facts.lines), Decimal(0))
    steps: list[Step] = []
    notes: list[str] = []

    limit = terms.daily_limit(policy.sum_insured, bool(facts.room and facts.room.is_icu))
    is_above_limit = bool(facts.room and not is_daycare and facts.room.rate_per_day > limit)
    lines = tuple(
        _line_result(line.description, line.amount, facts.room, limit, is_above_limit)
        for line in facts.lines
    )
    payable = sum(line.payable for line in lines)

    def apply(code: str, clause: str, new_amount: int, reason: str) -> None:
        nonlocal payable
        steps.append(Step(code, clause, payable, new_amount, reason))
        payable = new_amount

    copay = 0
    blocked = not_covered(policy, facts)
    if blocked:
        code, clause, reason = blocked
        apply(code, clause, 0, f"{reason} (clause {clause})")
    else:
        # The limit is for each eye.
        eyes = 2 if cat.treats_both_eyes(facts.diagnosis, facts.procedure) else 1
        eye_limit = terms.cataract_limit * eyes
        if cat.is_cataract(facts.diagnosis, facts.procedure) and payable > eye_limit:
            apply(
                "cataract_limit",
                "4.3",
                eye_limit,
                f"Cataract sub-limit {money(eye_limit)} (clause 4.3)",
            )
        if payable > policy.sum_insured:
            reason = f"Sum insured {money(policy.sum_insured)} (clause 1.3)"
            apply("sum_insured", "1.3", policy.sum_insured, reason)
        member, outside = _copay_shares(terms, rules, policy, facts)
        copay = member + outside
        base = Decimal(payable)
        if member:
            after = rupees(base * (100 - member) / 100)
            apply("copay", "6.1", after, f"Co-pay {member}% (clause 6.1)")
        if outside:
            after = rupees(base * (100 - copay) / 100)
            reason = f"Non-network hospital co-pay {outside}% (clause CR-2)"
            if outside < rules.non_network_copay:
                reason = (
                    f"Non-network hospital co-pay {rules.non_network_copay}%, held to {outside}%"
                    f" by the {rules.copay_cap}% total limit (clause CR-2)"
                )
            apply("non_network_copay", "CR-2", after, reason)

    if is_daycare:
        notes.append("Day-care claim: room limit and proportionate deduction do not apply")
        if not cat.is_listed_daycare_procedure(facts.diagnosis, facts.procedure):
            notes.append("Procedure is not on the day-care list, please check")
    elif facts.discharge_date == facts.admission_date and not cat.is_listed_daycare_procedure(
        facts.diagnosis, facts.procedure
    ):
        notes.append("Stay is under 24 hours (clause 1.1), please check that it is covered")
    actual_age = age_on(policy.date_of_birth, facts.admission_date)
    if terms.member_copay(actual_age) != terms.member_copay(policy.age):
        notes.append(
            f"Age at admission is {actual_age} but the core system shows {policy.age};"
            " co-pay uses the age at admission (clause 6.1)"
        )
    if rules.non_network_copay and facts.network is None:
        notes.append("Hospital network status is unknown; set it before deciding")

    if fraud_reasons:
        decision = Decision.QUERY
    elif payable <= 0:
        decision = Decision.REJECT
    elif not is_above_limit and not steps and payable >= billed * APPROVE_MIN_SHARE:
        decision = Decision.APPROVE
    else:
        decision = Decision.PARTIAL

    clauses = {line.clause for line in lines if line.clause != "2.1"} | {s.clause for s in steps}
    parts = [*fraud_reasons, *(step.reason for step in steps)]
    if is_above_limit and not blocked:
        parts.append("Room rent above the daily limit (clauses 4.1, 4.2)")
    summary = "; ".join(parts) or "Payable as per policy"
    label = "Day-care" if is_daycare else "Inpatient"

    return Adjudication(
        ruleset_version=rules.version,
        claim_type=claim_type,
        decision=decision,
        payable_amount=payable,
        total_billed=billed,
        lines=lines,
        steps=tuple(steps),
        clauses=tuple(sorted(clauses)),
        reason=f"{label} claim: {summary}",
        copay_percent=copay,
        notes=tuple(notes),
    )
