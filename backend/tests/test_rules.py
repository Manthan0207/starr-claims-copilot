"""Rules engine tests, including the 1 Jan 2027 cut-off."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.rules.engine import add_months, adjudicate, age_on, money
from app.rules.models import BillLine, ClaimFacts, ClaimType, Decision, Plan, Policy, RoomStay
from app.rules.rulesets import ruleset_for

BEFORE = date(2026, 12, 31)
AFTER = date(2027, 1, 1)


def make_policy(plan=Plan.FAMILY, **changes) -> Policy:
    values = {
        "policy_number": "STH1",
        "plan": plan,
        "member_name": "Asha Rao",
        "age": 45,
        "gender": "F",
        "date_of_birth": date(1981, 6, 1),
        "sum_insured": 500_000,
        "first_policy_start": date(2020, 1, 1),
    }
    return Policy(**{**values, **changes})


def make_facts(lines, admitted=BEFORE, nights=2, room=None, **changes) -> ClaimFacts:
    values = {
        "admission_date": admitted,
        "discharge_date": admitted + timedelta(days=nights),
        "diagnosis": "Pneumonia",
        "procedure": "Medical management",
        "lines": tuple(BillLine(name, Decimal(amount)) for name, amount in lines),
        "room": room and RoomStay(Decimal(room[0]), room[1], *room[2:]),
        "network": True,
    }
    return ClaimFacts(**{**values, **changes})


def test_version_is_picked_by_admission_date():
    assert ruleset_for(BEFORE).version == "2026.1"
    assert ruleset_for(AFTER).version == "2027.1"


def test_non_payables_are_removed_and_small_cuts_still_approve():
    result = adjudicate(make_policy(), make_facts([("Pharmacy", 50_000), ("Gloves", 650)]))
    assert (result.decision, result.payable_amount) == (Decision.APPROVE, 50_000)
    assert result.clauses == ("5.1",)


def test_large_non_payables_make_a_part_payment():
    result = adjudicate(make_policy(), make_facts([("Pharmacy", 29_900), ("Toiletries", 3_000)]))
    assert (result.decision, result.payable_amount) == (Decision.PARTIAL, 29_900)


def test_room_limit_and_proportionate_deduction():
    # Same figures as CLM008 in the client pack.
    lines = [
        ("Room rent", 35_000),
        ("Nursing charges", 4_000),
        ("Doctor visit charges", 6_000),
        ("Pharmacy", 3_100),
        ("Diagnostics", 4_400),
        ("Consumables", 4_100),
        ("Cosmetic charges", 250),
        ("Telephone charges", 400),
    ]
    result = adjudicate(make_policy(Plan.SMART), make_facts(lines, room=(7_000, 5)))
    assert result.payable_amount == 43_743
    assert result.total_billed == 57_250
    assert result.clauses == ("4.1", "4.2", "5.1")


def test_each_line_is_rounded_before_adding():
    lines = [("Room rent", 72_000), ("Nursing charges", 3_200), ("Doctor visit charges", 4_800)]
    policy = make_policy(Plan.SMART, sum_insured=1_000_000)
    result = adjudicate(policy, make_facts(lines, room=(18_000, 4)))
    assert result.payable_amount == 40_000 + 1_778 + 2_667


def test_icu_uses_the_higher_limit():
    lines = [("Room rent", 24_000), ("Nursing charges", 2_000)]
    result = adjudicate(make_policy(), make_facts(lines, room=(12_000, 2, True)))
    assert result.payable_amount == 26_000


def test_senior_cataract_applies_sub_limit_before_copay():
    facts = make_facts([("Surgeon fees", 84_000)], diagnosis="Cataract (H25.9)")
    result = adjudicate(make_policy(Plan.SENIOR), facts)
    assert result.payable_amount == 24_000
    assert result.clauses == ("4.3", "6.1")


def test_sum_insured_is_the_ceiling():
    result = adjudicate(make_policy(sum_insured=300_000), make_facts([("Pharmacy", 400_000)]))
    assert (result.payable_amount, result.decision) == (300_000, Decision.PARTIAL)


@pytest.mark.parametrize(("born", "copay"), [(date(1965, 12, 31), 10), (date(1966, 1, 1), 0)])
def test_smart_copay_uses_age_on_admission(born, copay):
    facts = make_facts([("Pharmacy", 10_000)], admitted=date(2026, 12, 31))
    policy = make_policy(Plan.SMART, date_of_birth=born)
    assert adjudicate(policy, facts).copay_percent == copay


@pytest.mark.parametrize(
    ("diagnosis", "gap", "decision"),
    [
        ("Dengue fever", 29, Decision.REJECT),
        ("Dengue fever", 30, Decision.APPROVE),
        ("Fracture of radius (S52.5)", 5, Decision.APPROVE),
    ],
)
def test_initial_waiting_period_skips_accidents(diagnosis, gap, decision):
    policy = make_policy(first_policy_start=BEFORE - timedelta(days=gap))
    facts = make_facts([("Pharmacy", 10_000)], diagnosis=diagnosis)
    assert adjudicate(policy, facts).decision == decision


def test_specific_waiting_period_ends_after_24_calendar_months():
    facts = make_facts([("Surgeon fees", 20_000)], diagnosis="Inguinal hernia")
    late = make_policy(first_policy_start=date(2025, 1, 1))
    done = make_policy(first_policy_start=date(2024, 12, 31))
    rejected = adjudicate(late, facts)
    assert (rejected.decision, rejected.payable_amount) == (Decision.REJECT, 0)
    assert "3.2" in rejected.clauses
    assert adjudicate(done, facts).decision == Decision.APPROVE


def test_fraud_returns_query_and_keeps_the_amount():
    result = adjudicate(make_policy(), make_facts([("Pharmacy", 10_000)]), ("Duplicate bill",))
    assert (result.decision, result.payable_amount) == (Decision.QUERY, 10_000)


# Change request: day-care claims.


@pytest.mark.parametrize(
    ("admitted", "claim_type", "payable"),
    [(BEFORE, ClaimType.INPATIENT, 9_000), (AFTER, ClaimType.DAYCARE, 18_000)],
)
def test_daycare_starts_on_the_cut_off_date(admitted, claim_type, payable):
    lines = [("Room rent", 12_000), ("Nursing charges", 6_000)]
    facts = make_facts(lines, admitted=admitted, nights=0, room=(12_000, 1))
    result = adjudicate(make_policy(), facts)
    assert (result.claim_type, result.payable_amount) == (claim_type, payable)


@pytest.mark.parametrize(
    "text",
    [
        "Day care procedure",
        "DAY-CARE",
        "Daycareprocedure done",
        "\u0921\u0947 \u0915\u0947\u092f\u0930",
    ],
)
def test_daycare_is_found_in_the_discharge_summary(text):
    facts = make_facts([("Pharmacy", 10_000)], admitted=AFTER, nights=1, discharge_text=text)
    result = adjudicate(make_policy(), facts)
    assert result.claim_type is ClaimType.DAYCARE
    assert result.reason.startswith("Day-care claim")


def test_daycare_keeps_the_other_rules():
    lines = [("Room rent", 20_000), ("Surgeon fees", 60_000), ("Gloves", 500)]
    facts = make_facts(
        lines, admitted=AFTER, nights=0, room=(20_000, 1), diagnosis="Cataract (H25.9)"
    )
    result = adjudicate(make_policy(Plan.SENIOR), facts)
    assert result.payable_amount == 24_000
    assert result.clauses == ("4.3", "5.1", "6.1")


def test_daycare_kidney_stones_still_wait_24_months():
    facts = make_facts(
        [("Surgeon fees", 60_000)],
        admitted=AFTER,
        nights=0,
        diagnosis="Kidney stones (N20.0)",
        procedure="Lithotripsy",
    )
    policy = make_policy(first_policy_start=date(2025, 6, 1))
    assert adjudicate(policy, facts).decision == Decision.REJECT


# Change request: non-network co-pay.


@pytest.mark.parametrize(
    ("plan", "born", "admitted", "network", "percent", "payable"),
    [
        (Plan.SENIOR, date(1955, 1, 1), AFTER, False, 30, 35_000),
        (Plan.SENIOR, date(1955, 1, 1), AFTER, True, 20, 40_000),
        (Plan.SENIOR, date(1955, 1, 1), BEFORE, False, 20, 40_000),
        (Plan.SMART, date(1960, 1, 1), AFTER, False, 25, 37_500),
        (Plan.SMART, date(1990, 1, 1), AFTER, False, 15, 42_500),
        (Plan.FAMILY, date(1960, 1, 1), AFTER, False, 15, 42_500),
        (Plan.FAMILY, date(1960, 1, 1), BEFORE, False, 0, 50_000),
    ],
)
def test_non_network_copay(plan, born, admitted, network, percent, payable):
    facts = make_facts([("Pharmacy", 50_000)], admitted=admitted, network=network)
    result = adjudicate(make_policy(plan, date_of_birth=born), facts)
    assert (result.copay_percent, result.payable_amount) == (percent, payable)


def test_daycare_and_non_network_together():
    lines = [("Room rent", 15_000), ("OT charges", 25_000), ("Telephone charges", 400)]
    facts = make_facts(lines, admitted=AFTER, nights=0, room=(15_000, 1), network=False)
    result = adjudicate(make_policy(Plan.SENIOR), facts)
    assert (result.claim_type, result.payable_amount) == (ClaimType.DAYCARE, 28_000)


def test_unknown_network_adds_a_note_but_no_copay():
    result = adjudicate(
        make_policy(), make_facts([("Pharmacy", 100)], admitted=AFTER, network=None)
    )
    assert result.payable_amount == 100
    assert any("network status is unknown" in note for note in result.notes)


def test_helpers():
    assert add_months(date(2024, 2, 29), 24) == date(2026, 2, 28)
    assert age_on(date(1965, 1, 2), date(2026, 1, 1)) == 60
    assert money(1_234_567) == "INR 12,34,567"
