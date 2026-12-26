"""Classifies a page and pulls out its fields."""

import re
from decimal import Decimal
from itertools import pairwise

from app.extraction.layout import Layout, join_boxes
from app.extraction.models import BillItem, Box, DocType, Field, PageData, PageText
from app.extraction.text import clean_diagnosis, find_amount, find_date, split_name, split_words
from app.rules.categories import is_discount, is_room, is_summary, mentions_daycare

_ROOM = re.compile(
    r"^(?P<kind>.*?)\s*@\s*(?:Rs|INR|\u20b9)?\.?\s*(?P<rate>[\d,.]+)\s*/?\s*day\D{0,4}(?P<days>\d+)",
    re.IGNORECASE,
)
_BILL_NUMBER = re.compile(r"[A-Z0-9]{2,6}\s*/\s*20\d\d\s*/\s*\d+")


def classify(text: str) -> DocType:
    key = re.sub(r"[^a-z]", "", text.lower())
    if "dischargesummary" in key or "dateofdischarge" in key:
        return DocType.DISCHARGE
    if "finalbill" in key or "particulars" in key or ("invoice" in key and "total" in key):
        return DocType.BILL
    if "suminsured" in key or ("member" in key and "policyno" in key):
        return DocType.ID_CARD
    if re.search(r"haemoglobin|hemoglobin|platelets|creatinine|diagnosticslab|collected", key):
        return DocType.LAB
    if re.search(r"mbbs|\brx|prescription", text, re.IGNORECASE):
        return DocType.PRESCRIPTION
    return DocType.OTHER


class _Reader:
    """Collects typed fields from one page."""

    def __init__(self, page: PageText):
        self.layout = Layout(page)
        self.fields: dict[str, Field] = {}

    def add(self, name: str, convert, *labels: str) -> None:
        found = self.layout.find(*labels)
        if not found:
            return
        raw, box, score = found
        value = convert(raw)
        if value not in (None, ""):
            self.fields[name] = Field(str(value), box, score)

    def date(self, name: str, *labels: str) -> None:
        self.add(name, lambda raw: (d := find_date(raw)) and d.isoformat(), *labels)

    def policy_number(self) -> None:
        self.add("policy_number", lambda raw: re.sub(r"[^A-Z0-9]", "", raw.upper()), "Policy No")


def _age(raw: str) -> str | None:
    match = re.search(r"\d{1,3}", raw)
    return match[0] if match else None


def _sex(raw: str) -> str | None:
    match = re.search(r"(?:^|/|\s|\d)([MF])(?:ale|emale)?\W*$", raw.strip(), re.IGNORECASE)
    return match[1].upper() if match else None


def _bill_number(raw: str) -> str:
    match = _BILL_NUMBER.search(raw.upper())
    if not match:
        return raw.strip()
    prefix, year, serial = (part.strip() for part in match[0].split("/"))
    return f"{prefix.replace('0', 'O')}/{year}/{serial}"


def _hospital(reader: _Reader) -> None:
    for item in reader.layout.items[:3]:
        text = item.line.text
        if re.search(r"[A-Za-z]{4}", text) and not re.search(r"final|discharge", text, re.I):
            name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).replace(".", " ").strip()
            reader.fields["hospital"] = Field(name, item.line.box, item.line.score)
            return


def bill_item(description: str, amount: Decimal, box: Box, score: float) -> BillItem | None:
    """Build a bill line. Subtotals are skipped and discounts are taken off."""
    if is_summary(description):
        return None
    if is_discount(description):
        amount = -abs(amount)
    return BillItem(description, amount, box, score)


def _bill_items(reader: _Reader) -> tuple[BillItem, ...]:
    layout = reader.layout
    keys = [re.sub(r"[^a-z]", "", item.line.text.lower()) for item in layout.items]
    header = next((i for i, key in enumerate(keys) if key.startswith("particulars")), None)
    total = next(
        (i for i, k in enumerate(keys) if k in ("total", "grandtotal", "totalamount")), None
    )
    if header is None or total is None:
        return ()
    top, bottom = layout.items[header].middle, layout.items[total].middle
    items: list[BillItem | None] = []
    for item in layout.items:
        text = item.line.text
        inside = top + 0.4 * layout.line_height < item.middle < bottom - 0.4 * layout.line_height
        if not inside or find_amount(text) is not None or not re.search(r"[A-Za-z]{2}", text):
            continue
        # Some scans join the item and its amount into one line of text.
        joined = re.match(r"^(\D+?)\s*([\d,]+[.,]\d\d)$", text)
        if joined and (amount := find_amount(joined[2])) is not None:
            items.append(
                bill_item(
                    split_words(joined[1].strip(" .:-")), amount, item.line.box, item.line.score
                )
            )
            continue
        value = layout.right_of(item)
        amount = find_amount(value.line.text.strip(" -()")) if value else None
        if value and amount is not None:
            box = join_boxes(item.line.box, value.line.box)
            score = min(item.line.score, value.line.score)
            items.append(bill_item(split_words(text.strip(" .:")), amount, box, score))
    return tuple(item for item in items if item)


def _parse_bill(reader: _Reader) -> tuple[BillItem, ...]:
    _hospital(reader)
    reader.add("bill_number", _bill_number, "Bill No", "Invoice No")
    reader.date("bill_date", "Bill Date", "Invoice Date")
    reader.add("patient_name", split_name, "Patient", "Patient Name", "Name")
    reader.add("age", _age, "Age / Sex", "Age/Sex", "Age")
    reader.add("sex", _sex, "Age / Sex", "Age/Sex", "Sex")
    reader.policy_number()
    reader.date("admission_date", "Admitted", "Date of admission", "Admission Date")
    reader.date("discharge_date", "Discharged", "Date of discharge", "Discharge Date")
    reader.add("total", find_amount, "TOTAL", "Grand Total", "Total Amount")
    if "total" not in reader.fields:
        for item in reader.layout.items:
            if re.sub(r"[^a-z]", "", item.line.text.lower()) == "total":
                value = reader.layout.right_of(item)
                amount = find_amount(value.line.text) if value else None
                if value and amount is not None:
                    box = join_boxes(item.line.box, value.line.box)
                    reader.fields["total"] = Field(str(amount), box, value.line.score)
    for item in reader.layout.items:
        if match := _ROOM.search(item.line.text):
            rate = find_amount(match["rate"])
            kind = re.sub(r"(?i)^\s*room\s*[:;]\s*", "", match["kind"]).strip()
            box, score = item.line.box, item.line.score
            reader.fields["room_type"] = Field(split_words(kind), box, score)
            reader.fields["room_rate"] = Field(str(rate or Decimal(0)), box, score)
            reader.fields["room_days"] = Field(match["days"], box, score)
            break
    return _bill_items(reader)


def _daycare_text(reader: _Reader) -> None:
    """Find the words "day care", also when they are split over two printed lines."""
    lines = [item.line for item in reader.layout.items]
    found = next((line for line in lines if mentions_daycare(line.text)), None)
    if found:
        reader.fields["daycare_text"] = Field(found.text, found.box, found.score)
        return
    for upper, lower in pairwise(lines):
        if re.search(r"\bday\W*$", upper.text, re.I) and re.match(r"care\b", lower.text):
            text, box = f"{upper.text} {lower.text}", join_boxes(upper.box, lower.box)
            reader.fields["daycare_text"] = Field(text, box, min(upper.score, lower.score))
            return


def _parse_discharge(reader: _Reader) -> None:
    _hospital(reader)
    reader.add("patient_name", split_name, "Name", "Patient Name", "Patient")
    reader.add("age", _age, "Age", "Age / Sex")
    reader.add("sex", _sex, "Sex", "Age / Sex")
    reader.date("admission_date", "Date of admission", "Admitted", "Admission Date")
    reader.date("discharge_date", "Date of discharge", "Discharged", "Discharge Date")
    found = reader.layout.find("Diagnosis", "Final Diagnosis")
    if found:
        name, code = clean_diagnosis(found[0])
        reader.fields["diagnosis"] = Field(name, found[1], found[2])
        if code:
            reader.fields["diagnosis_code"] = Field(code, found[1], found[2])
    reader.add("procedure", split_words, "Procedure")
    reader.add("claim_note", split_words, "Admission type", "Type of admission", "Type")
    _daycare_text(reader)


def parse_page(page: PageText) -> PageData:
    doc_type = classify(page.text)
    reader = _Reader(page)
    items: tuple[BillItem, ...] = ()
    if doc_type is DocType.BILL:
        items = _parse_bill(reader)
    elif doc_type is DocType.DISCHARGE:
        _parse_discharge(reader)
    elif doc_type is DocType.ID_CARD:
        reader.add("patient_name", split_name, "Member", "Name")
        reader.policy_number()
        reader.add("plan", split_name, "Plan")
        reader.date("date_of_birth", "DOB", "Date of birth")
        reader.add(
            "sum_insured",
            lambda raw: find_amount(re.sub(r"(?i)^(rs|inr)\.?\s*", "", raw).replace("o", "0")),
            "Sum insured",
        )
    elif doc_type is DocType.LAB:
        _hospital(reader)
        reader.add(
            "patient_name", lambda raw: split_name(re.split(r"(?i)collected", raw)[0]), "Patient"
        )
        for line in page.lines:
            match = re.search(r"collected\s*[:;]?(.*)", line.text, re.IGNORECASE)
            if match and (day := find_date(match[1])):
                reader.fields["collected_date"] = Field(day.isoformat(), line.box, line.score)
    elif doc_type is DocType.PRESCRIPTION:
        reader.add("patient_name", split_name, "Name", "Patient")
        reader.date("prescription_date", "Date")
    return PageData(doc_type, reader.fields, items)


def problems(data: PageData) -> list[str]:
    """List reasons to read the page again before trusting it."""
    needed = {
        DocType.BILL: ("patient_name", "admission_date", "discharge_date", "total", "bill_number"),
        DocType.DISCHARGE: ("patient_name", "admission_date", "discharge_date", "diagnosis"),
        DocType.ID_CARD: ("patient_name", "policy_number"),
        DocType.PRESCRIPTION: ("patient_name",),
        DocType.LAB: ("patient_name",),
    }
    if data.doc_type is DocType.OTHER:
        return ["page type not recognised"]
    issues = [f"{name} missing" for name in needed[data.doc_type] if name not in data.fields]
    if data.doc_type is DocType.BILL:
        total = data.number("total")
        if not data.items:
            issues.append("no bill lines")
        elif total is not None and total != sum(item.amount for item in data.items):
            issues.append("total differs from lines")
        rate, days = data.number("room_rate"), data.number("room_days")
        rooms = [i.amount for i in data.items if is_room(i.description)]
        if rate and days and rooms and sum(rooms) != rate * days:
            issues.append("room rent differs from rate and days")
        if rooms and not rate:
            issues.append("room rate missing")
    return issues
