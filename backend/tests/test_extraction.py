from datetime import date
from decimal import Decimal

import pytest

from app.extraction.models import DocType
from app.extraction.parse import parse_page, problems
from app.extraction.text import clean_diagnosis, find_amount, find_date, split_name, split_words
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
