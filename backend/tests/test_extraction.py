from datetime import date
from decimal import Decimal

import pytest

from app.extraction.assemble import PageReading, assemble, to_facts
from app.extraction.models import DocType
from app.extraction.parse import parse_page, problems
from app.extraction.text import clean_diagnosis, find_amount, find_date, split_name, split_words
from app.rules.categories import categorise, is_summary, mentions_daycare
from tests.helpers import bill_rows, discharge_rows, page


@pytest.mark.parametrize("tilt", [-5, -2, 0, 3, 6])
def test_bill_is_read_on_tilted_pages(tilt):
    data = parse_page(page(bill_rows(), tilt))
    assert data.doc_type is DocType.BILL
    assert data.get("patient_name") == "Asha Rao"
    assert data.get("bill_number") == "APO/2026/10001"
    assert (data.get("room_rate"), data.get("room_days")) == ("5000", "2")
    assert [item.amount for item in data.items] == [10_000, 2_000, 3_000, 250]
    assert data.items[1].description == "Nursing charges"
    assert problems(data) == []


def test_discharge_summary_fields():
    data = parse_page(page(discharge_rows(note="Day-care procedure done."), 2))
    assert data.doc_type is DocType.DISCHARGE
    assert data.get("diagnosis") == "Dengue fever"
    assert data.get("procedure") == "Medical management"
    assert data.day("admission_date") == date(2026, 11, 1)
    assert "Day-care" in data.get("daycare_text")


def test_daycare_split_over_two_lines_is_found():
    rows = [
        *discharge_rows(note="Patient was treated as a day"),
        ("care admission and sent home.",),
    ]
    assert mentions_daycare(parse_page(page(rows)).get("daycare_text"))


@pytest.mark.parametrize("note", ["One tablet a day. Care of the wound.", "Review after 7 days."])
def test_other_uses_of_day_are_not_daycare(note):
    assert parse_page(page(discharge_rows(note=note))).get("daycare_text") is None


def test_bill_problems_ask_for_a_second_look():
    data = parse_page(page(bill_rows(total="95,250.00")))
    assert problems(data) == ["total differs from lines"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-11-05", date(2026, 11, 5)),
        ("2O26-11-O5", date(2026, 11, 5)),
        ("05/11/2026", date(2026, 11, 5)),
        ("5 Nov 2026", date(2026, 11, 5)),
        ("Nov 5, 2026", date(2026, 11, 5)),
        ("2026-71-05", None),
        ("no date", None),
    ],
)
def test_find_date(text, expected):
    assert find_date(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("30,000.00", Decimal("30000.00")),
        ("30.000,00", Decimal("30000.00")),
        ("Rs 1,25,000", Decimal(125000)),
        ("450", Decimal(450)),
        ("Gloves", None),
    ],
)
def test_find_amount(text, expected):
    assert find_amount(text) == expected


def test_joined_words_are_repaired():
    assert split_name("RekhaRao") == "Rekha Rao"
    assert split_words("Openreductioninternalfixation") == "Open reduction internal fixation"
    assert split_words("Phacoemulsificationwith-lOL") == "Phacoemulsification with IOL"
    assert clean_diagnosis("Fractureofradius(S52.5)") == ("Fracture of radius", "S52.5")
    assert clean_diagnosis("Type2diabetesmellitus(E11.9)")[0] == "Type 2 diabetes mellitus"


@pytest.mark.parametrize(
    ("description", "category"),
    [("TV charges", "other"), ("RMO charges", "doctor_visit"), ("Nursingcharge", "nursing")],
)
def test_similar_bill_items_are_not_confused(description, category):
    assert categorise(description) == category


def bill_with(*lines, total):
    rows = bill_rows(total=total)
    start = rows.index(("Particulars", "Amount (Rs)")) + 1
    end = next(i for i, row in enumerate(rows) if row[0] == "TOTAL")
    return parse_page(page([*rows[:start], *lines, *rows[end:]]))


def test_subtotals_are_not_counted_as_charges():
    lines = [("Room rent", "10,000.00"), ("Section total", "10,000.00"), ("Pharmacy", "3,000.00")]
    data = bill_with(*lines, ("Sub Total", "13,000.00"), total="13,000.00")
    assert [item.amount for item in data.items] == [10_000, 3_000]
    assert problems(data) == []


@pytest.mark.parametrize("printed", ["500.00", "-500.00", "(500.00)"])
def test_discount_is_taken_off_the_bill(printed):
    data = bill_with(("Room rent", "10,000.00"), ("Discount", printed), total="9,500.00")
    assert [item.amount for item in data.items] == [10_000, -500]
    assert problems(data) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Room Total", True), ("Net Amount", False), ("Total knee replacement implant", False)],
)
def test_summary_lines(text, expected):
    assert is_summary(text) is expected


@pytest.mark.parametrize(("wording", "is_icu"), [("Bed charges", False), ("ICU charges", True)])
def test_room_limit_needs_no_printed_rate(wording, is_icu):
    rows = [row for row in bill_rows() if row[0] != "Room:"]
    rows = [(wording, *row[1:]) if row[0] == "Room rent" else row for row in rows]
    claim = assemble([PageReading("1", parse_page(page(rows)))], None)
    room = to_facts(claim, None).room
    assert (room.rate_per_day, room.days, room.is_icu) == (5_000, 2, is_icu)
