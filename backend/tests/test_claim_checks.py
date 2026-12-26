"""Claim assembly and fraud checks."""

from datetime import date

import pytest

from app.extraction.assemble import (
    PageReading,
    assemble,
    bill_key,
    bills_without_stay,
    content_key,
    to_facts,
)
from app.extraction.models import DocType, PageData
from app.extraction.parse import parse_page
from app.fraud.names import same_person
from app.fraud.signals import FraudFlag, find_signals
from app.llm.second_look import merge
from app.rules.models import Plan, Policy
from tests.helpers import bill_rows, discharge_rows, page, shop_rows

POLICY = Policy(
    "STH2400001", Plan.SMART, "Asha Rao", 45, "F", date(1981, 6, 1), 500_000, date(2020, 1, 1)
)


def reading(page_id, rows):
    return PageReading(page_id, parse_page(page(rows)))


def flags(*readings, duplicates=None):
    claim = assemble(readings, POLICY)
    return {signal.flag for signal in find_signals(claim, POLICY, duplicates or {})}


def test_clean_claim_has_no_flags():
    assert flags(reading("b", bill_rows()), reading("d", discharge_rows())) == set()


def test_repeated_page_is_counted_once_and_is_not_fraud():
    pages = [reading("b1", bill_rows()), reading("b2", bill_rows()), reading("d", discharge_rows())]
    claim = assemble(pages, POLICY)
    assert claim.total_billed == 15_250
    assert find_signals(claim, POLICY, {}) == []


def test_total_mismatch():
    assert flags(reading("b", bill_rows(total="55,250.00"))) == {FraudFlag.TOTAL_MISMATCH}


def test_discharge_before_admission_is_flagged_and_estimated():
    pages = [
        reading("b", bill_rows(discharged="2026-10-30")),
        reading("d", discharge_rows(discharged="2026-10-30")),
    ]
    assert flags(*pages) == {FraudFlag.IMPOSSIBLE_DATES}
    claim = assemble(pages, POLICY)
    assert claim.get("discharge_date") == "2026-11-03"
    assert claim.get("printed_discharge_date") == "2026-10-30"


def test_future_admission_is_allowed():
    dates = {"admitted": "2027-01-04", "discharged": "2027-01-06"}
    assert flags(reading("b", bill_rows(**dates)), reading("d", discharge_rows(**dates))) == set()


@pytest.mark.parametrize("change", [{"name": "Asha Das"}, {"age": "61 years"}])
def test_name_or_age_mismatch(change):
    pages = [reading("b", bill_rows()), reading("d", discharge_rows(**change))]
    assert flags(*pages) == {FraudFlag.NAME_AGE_MISMATCH}


def test_duplicate_bill_flag_names_the_earlier_claim():
    claim = assemble([reading("b", bill_rows())], POLICY)
    signal = find_signals(claim, POLICY, {"b": "CLM004"})[0]
    assert signal.flag is FraudFlag.DUPLICATE_BILL
    assert "CLM004" in signal.reason


def test_bill_keys_survive_a_changed_number():
    first, second = reading("a", bill_rows()), reading("b", bill_rows(number="APO/2026/99999"))
    assert bill_key(first) != bill_key(second)
    assert content_key(first) == content_key(second)


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("Ramesh lyer", "Ramesh Iyer", True),
        ("Calitha Joshi", "Lalitha Joshi", True),
        ("Arvind Chavhan", "Arvind Chauhan", True),
        ("Rao Asha", "Asha Rao", True),
        ("Mrs. Asha Rao", "Asha Rao", True),
        ("Rekha Rao", "Rekha Bhatt", False),
        ("Arvind Rao", "Arvind Das", False),
        ("Rekha Kulkami", "Rekha Kulkarni", True),
        ("Anita Joshi", "Sunita Joshi", False),
    ],
)
def test_same_person(first, second, expected):
    assert same_person(first, second) is expected


def test_facts_carry_room_and_daycare_text():
    pages = [
        reading("b", bill_rows(room="ICU @ Rs 5,000/day x 2")),
        reading("d", discharge_rows(note="Admitted under day care.")),
    ]
    facts = to_facts(assemble(pages, POLICY), network=False)
    assert facts.room.is_icu and facts.room.days == 2
    assert "day care" in facts.discharge_text
    assert facts.network is False


def test_names_from_hindi_pages_allow_spelling_variants():
    assert same_person("Meera Nayar", "Meera Nair", loose=True)
    assert not same_person("Meera Nayar", "Meera Nair")
    assert not same_person("Meera Joshi", "Meera Nair", loose=True)


def test_unrelated_page_with_another_name_is_not_fraud():
    data = parse_page(page(bill_rows(name="Rahul Verma")))
    stray = PageReading("x", PageData(DocType.OTHER, data.fields, ()))
    assert flags(reading("b", bill_rows()), reading("d", discharge_rows()), stray) == set()


def test_bill_without_stay_dates_is_doubted():
    hospital = PageReading("b", parse_page(page(bill_rows())), "file1")
    shop = PageReading("s", parse_page(page(shop_rows())), "file1")
    second_page = PageReading("p", parse_page(page(shop_rows(number=None))), "file1")
    assert bills_without_stay([hospital, shop, second_page]) == [shop]


def test_model_can_say_that_a_bill_is_not_medical():
    shop, hospital = parse_page(page(shop_rows())), parse_page(page(bill_rows()))
    other = PageData(DocType.OTHER, {}, ())
    assert merge(shop, other).doc_type is DocType.OTHER
    assert merge(hospital, other).doc_type is DocType.BILL
