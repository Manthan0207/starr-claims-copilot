"""Builds fake OCR pages so parsing tests need no images."""

import math

from app.extraction.models import PageText, TextLine

WIDTH, HEIGHT = 850, 1100


def page(rows: list[tuple[str, ...]], tilt_degrees: float = 0.0) -> PageText:
    """Lay out rows of text, with later cells to the right, then tilt the page."""
    angle = math.radians(tilt_degrees)
    lines = []
    for index, row in enumerate(rows):
        for column, text in enumerate(row):
            x, y = 60 + column * 380, 60 + index * 30
            width = 9 * len(text)
            centre_x, centre_y = x + width / 2, y + 10
            turned_x = centre_x * math.cos(angle) - centre_y * math.sin(angle)
            turned_y = centre_x * math.sin(angle) + centre_y * math.cos(angle)
            half = (20 + width * abs(math.tan(angle))) / 2
            box = (
                (turned_x - width / 2) / WIDTH,
                (turned_y - half) / HEIGHT,
                (turned_x + width / 2) / WIDTH,
                (turned_y + half) / HEIGHT,
            )
            lines.append(TextLine(text, box, 0.98))
    return PageText(tuple(lines), WIDTH, HEIGHT)


def bill_rows(**changes) -> list[tuple[str, ...]]:
    values = {
        "number": "APO/2026/10001",
        "name": "Asha Rao",
        "age": "45 / F",
        "admitted": "2026-11-01",
        "discharged": "2026-11-03",
        "room": "Single room @ Rs 5,000/day x 2",
        "total": "15,250.00",
        **changes,
    }
    return [
        ("Apollo Lite Clinic",),
        ("FINAL BILL / INVOICE",),
        ("Bill No:", values["number"]),
        ("Bill Date:", values["discharged"]),
        ("Patient:", values["name"]),
        ("Age / Sex:", values["age"]),
        ("Policy No:", "STH2400001"),
        ("Admitted:", values["admitted"]),
        ("Discharged:", values["discharged"]),
        ("Room:", values["room"]),
        ("Particulars", "Amount (Rs)"),
        ("Room rent", "10,000.00"),
        ("Nursingcharges", "2,000.00"),
        ("Pharmacy", "3,000.00"),
        ("Gloves", "250.00"),
        ("TOTAL", values["total"]),
        ("Authorised signatory",),
    ]


def discharge_rows(**changes) -> list[tuple[str, ...]]:
    values = {
        "name": "Asha Rao",
        "age": "45 years",
        "admitted": "2026-11-01",
        "discharged": "2026-11-03",
        "diagnosis": "Denguefever(A90)",
        "note": "Discharged in stable condition.",
        **changes,
    }
    return [
        ("Apollo Lite Clinic",),
        ("DISCHARGE SUMMARY",),
        ("Name:", values["name"]),
        ("Age:", values["age"]),
        ("Sex:", "F"),
        ("Date of admission:", values["admitted"]),
        ("Date of discharge:", values["discharged"]),
        ("Diagnosis:", values["diagnosis"]),
        ("Procedure:", "Medicalmanagement"),
        (values["note"],),
    ]


def shop_rows(number: str | None = "SG/2026/8812") -> list[tuple[str, ...]]:
    """A restaurant bill, which looks like a hospital bill to a simple reader."""
    return [
        ("Spice Garden Restaurant",),
        ("TAX INVOICE",),
        *([("Bill No:", number)] if number else []),
        ("Particulars", "Amount (Rs)"),
        ("Butter naan", "240.00"),
        ("Veg biryani", "520.00"),
        ("TOTAL", "760.00"),
    ]
