"""Unusual wording and diagnoses that the client's sample claims do not contain."""

from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.llm import clauses
from app.policies.library import clauses_for
from app.rules.categories import categorise, is_accident, mentions_daycare
from app.rules.engine import adjudicate, waiting_period
from app.rules.models import Decision, Plan
from tests.test_rules import AFTER, make_facts, make_policy


@pytest.mark.parametrize(
    ("description", "category"),
    [
        ("Surgical gloves", "gloves"),
        ("Admission kit charges", "admission_kit"),
        ("Documentation fee", "documentation"),
        ("Attendant food", "attendant_diet"),
        ("Patient diet charges", "other"),
        ("Other charges", "other"),
        ("Room rent (ICU)", "room_rent"),
        ("Deluxe room rent", "room_rent"),
        ("Recovery room charges", "other"),
        ("Doctor consultation", "doctor_visit"),
        ("Nursing care", "nursing"),
        ("OT", "ot"),
    ],
)
def test_bill_wording(description, category):
    assert categorise(description) == category


@pytest.mark.parametrize(
    ("diagnosis", "expected"),
    [
        ("Fracture of radius (S52.5)", True),
        ("Dog bite", True),
        ("Road traffic accident", True),
        ("Acute kidney injury (N17.9)", False),
        ("Acute kidney injury", False),
        ("Cerebrovascular accident", False),
        ("Heartburn", False),
    ],
)
def test_only_real_accidents_skip_the_first_30_days(diagnosis, expected):
    assert is_accident(diagnosis) is expected


@pytest.mark.parametrize(
    ("diagnosis", "procedure", "is_blocked"),
    [
        ("Inguinal hernia (K40.9)", "Laparoscopic hernia repair", True),
        ("Umbilical hernia (K42.9)", "Laparoscopic hernia repair", False),
        ("Renal stone", "Lithotripsy", True),
        ("Gallstones (K80.2)", "Lithotripsy", False),
    ],
)
def test_two_year_wait_covers_only_listed_conditions(diagnosis, procedure, is_blocked):
    policy = make_policy(first_policy_start=AFTER - timedelta(days=400))
    facts = make_facts([("Pharmacy", 900)], AFTER, diagnosis=diagnosis, procedure=procedure)
    assert bool(waiting_period(policy, facts)) is is_blocked


@pytest.mark.parametrize("diagnosis", ["Cosmetic rhinoplasty (Z41.1)", "Self-inflicted injury"])
def test_excluded_treatment_is_rejected(diagnosis):
    result = adjudicate(make_policy(), make_facts([("Pharmacy", 900)], diagnosis=diagnosis))
    assert (result.decision, result.payable_amount) == (Decision.REJECT, 0)
    assert result.clauses == ("5.2",)


def test_cataract_limit_is_for_each_eye():
    facts = make_facts([("Pharmacy", 90_000)], diagnosis="Bilateral cataract (H25.9)")
    assert adjudicate(make_policy(Plan.FAMILY), facts).payable_amount == 70_000


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Treated as a day-care case", True),
        ("1 day care procedure", True),
        ("Not a day care case", False),
        ("Everyday care of the wound", False),
        ("5 day care in ICU", False),
    ],
)
def test_daycare_wording(text, expected):
    assert mentions_daycare(text) is expected


def test_half_rupee_is_rounded_up_after_a_proportionate_cut():
    lines = [("Nursing charges", 38_700)]
    policy = make_policy(Plan.SENIOR, date_of_birth=date(1950, 1, 1))
    result = adjudicate(policy, make_facts(lines, room=(24_000, 1)))
    assert result.lines[0].payable == 8_063
    assert result.lines[0].billed == Decimal(38_700)


def test_short_stay_and_age_difference_are_pointed_out():
    policy = make_policy(Plan.SMART, age=61, date_of_birth=date(1965, 12, 31))
    facts = make_facts([("Pharmacy", 900)], admitted=date(2026, 10, 2), nights=0)
    result = adjudicate(policy, facts)
    assert result.payable_amount == 900
    assert "under 24 hours" in result.notes[0]
    assert "core system shows 61" in result.notes[1]


def test_points_to_check_leave_out_applied_clauses(monkeypatch):
    texts = clauses_for(Plan.SMART, date(2026, 10, 2))
    points = [{"clause": c, "quote": texts[c], "point": "Check this"} for c in ("5.1", "1.1")]
    monkeypatch.setattr(clauses, "ask", lambda *a, **k: {"clauses": [], "review_points": points})
    result = adjudicate(make_policy(Plan.SMART), make_facts([("Pharmacy", 900), ("Gloves", 50)]))
    _, items = clauses.explain(Plan.SMART, date(2026, 10, 2), {}, asdict(result), "claim")
    assert [item["clause"] for item in items["clauses"]] == ["5.1"]
    assert [item["clause"] for item in items["review_points"]] == ["1.1"]
