"""Our own claims for the 2027 change request, drawn as tilted scans and photos.

Each `why` shows how the expected amount was worked out without the rules engine.
"""

import io
import random
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

SIZE = (850, 1100)


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    plan: str
    born: str
    admitted: str
    discharged: str
    diagnosis: str
    procedure: str
    room: tuple[str, int, int] | None
    lines: tuple[tuple[str, int], ...]
    network: bool
    decision: str
    payable: int
    claim_type: str
    why: str
    note: str = "Recovery uneventful."
    sum_insured: int = 500_000
    policy_start: str = "2021-04-01"
    printed_total: int | None = None
    fraud: tuple[str, ...] = field(default=())

    @property
    def total(self) -> int:
        return sum(amount for _, amount in self.lines)

    @property
    def policy(self) -> dict:
        return {
            "policy_number": f"STH27{self.id[-2:]}000",
            "plan": self.plan,
            "member_name": "Meera Nair",
            "age": int(self.admitted[:4]) - int(self.born[:4]),
            "gender": "F",
            "date_of_birth": self.born,
            "sum_insured": self.sum_insured,
            "first_policy_start": self.policy_start,
        }


DIALYSIS = ("Chronic kidney disease (N18.6)", "Haemodialysis")
CHEMO = ("Breast cancer (C50.9)", "Chemotherapy")
CATARACT = ("Cataract (H25.9)", "Phacoemulsification with IOL")
DENGUE = ("Dengue fever (A90)", "Medical management")

CASES: tuple[Case, ...] = (
    Case(
        "DC01", "day-care", "FAMILY", "1980-03-02", "2027-01-05", "2027-01-05", *DIALYSIS,
        ("Single room", 9_000, 1),
        (("Room rent", 9_000), ("Nursing charges", 3_000), ("Consumables", 8_000)),
        True, "approve", 20_000, "daycare",
        "Same-day stay: no room limit. 9,000 + 3,000 + 8,000",
    ),
    Case(
        "DC02", "day-care", "SMART", "1975-08-20", "2027-01-11", "2027-01-12", *CHEMO,
        ("Single room", 10_000, 1),
        (("Room rent", 10_000), ("Doctor visit charges", 4_000), ("Pharmacy", 46_000),
         ("Toiletries", 500)),
        True, "approve", 60_000, "daycare",
        "Summary says day-care, so the 5,000 limit is skipped. Only toiletries are removed",
        note="Treated as a day-care procedure.",
    ),
    Case(
        "DC03", "day-care", "SENIOR", "1955-02-10", "2027-02-03", "2027-02-03", *CATARACT,
        ("Single room", 9_000, 1),
        (("Room rent", 9_000), ("Surgeon fees", 40_000), ("Implants", 20_000), ("Gloves", 400)),
        True, "partial", 24_000, "daycare",
        "Cataract limit 30,000, then 20% co-pay",
    ),
    Case(
        "DC04", "day-care", "FAMILY", "1984-06-15", "2027-01-20", "2027-01-20",
        "Kidney stones (N20.0)", "Lithotripsy", None,
        (("Surgeon fees", 30_000), ("OT charges", 15_000), ("Consumables", 5_000)),
        True, "reject", 0, "daycare",
        "Policy started 2026-02-01, so the 24-month wait still applies",
        policy_start="2026-02-01",
    ),
    Case(
        "DC05", "cut-off", "FAMILY", "1980-03-02", "2026-12-31", "2026-12-31", *DIALYSIS,
        ("Single room", 9_000, 1),
        (("Room rent", 9_000), ("Nursing charges", 3_000), ("Consumables", 8_000)),
        True, "partial", 16_000, "inpatient",
        "One day before the change: room 6,000, nursing 3,000 x 6/9 = 2,000, plus 8,000",
    ),
    Case(
        "NN01", "non-network", "SENIOR", "1956-05-05", "2027-01-08", "2027-01-11", *DENGUE,
        ("Single room", 4_000, 3),
        (("Room rent", 12_000), ("Doctor visit charges", 6_000), ("Pharmacy", 32_000)),
        False, "partial", 35_000, "inpatient",
        "The client's example: 50,000 with 20% + 15% held to 30%",
    ),
    Case(
        "NN02", "non-network", "SMART", "1960-01-15", "2027-01-08", "2027-01-10", *DENGUE,
        ("Single room", 5_000, 2),
        (("Room rent", 10_000), ("Nursing charges", 2_000), ("Pharmacy", 28_000)),
        False, "partial", 30_000, "inpatient",
        "Aged 66: 10% + 15% = 25% of 40,000",
    ),
    Case(
        "NN03", "non-network", "FAMILY", "1990-09-09", "2027-03-01", "2027-03-04", *DENGUE,
        ("Single room", 12_000, 3),
        (("Room rent", 36_000), ("Nursing charges", 6_000), ("Pharmacy", 9_000)),
        False, "partial", 25_500, "inpatient",
        "Room 18,000, nursing 3,000, pharmacy 9,000 = 30,000, then 15%",
    ),
    Case(
        "NN04", "cut-off", "SENIOR", "1956-05-05", "2026-12-31", "2027-01-03", *DENGUE,
        ("Single room", 4_000, 3),
        (("Room rent", 12_000), ("Doctor visit charges", 6_000), ("Pharmacy", 32_000)),
        False, "partial", 40_000, "inpatient",
        "Admitted in 2026, discharged in 2027: old rules, 20% only",
    ),
    Case(
        "NN05", "non-network", "FAMILY", "1990-09-09", "2027-01-01", "2027-01-03", *DENGUE,
        ("ICU", 10_000, 2),
        (("Room rent", 20_000), ("Diagnostics", 20_000)),
        False, "partial", 34_000, "inpatient",
        "First day of the change. ICU is under 12,000, then 15% of 40,000",
    ),
    Case(
        "BO01", "both", "SENIOR", "1950-12-01", "2027-01-15", "2027-01-15", *DIALYSIS,
        ("Single room", 8_000, 1),
        (("Room rent", 8_000), ("Nursing charges", 2_000), ("Consumables", 10_000),
         ("Admission kit", 600)),
        False, "partial", 14_000, "daycare",
        "20,000 after removing the kit, no room limit, then 30%",
    ),
    Case(
        "BO02", "both", "SMART", "1988-04-04", "2027-02-10", "2027-02-10",
        "Chronic tonsillitis (J35.0)", "Tonsillectomy",
        ("Single room", 7_500, 1),
        (("Room rent", 7_500), ("Surgeon fees", 22_500), ("OT charges", 10_000)),
        False, "partial", 34_000, "daycare",
        "40,000 with no room limit, then 15%",
    ),
    Case(
        "BO03", "both", "SMART", "1970-07-07", "2027-02-20", "2027-02-21", *CATARACT,
        ("Single room", 6_000, 1),
        (("Room rent", 6_000), ("Surgeon fees", 50_000), ("Implants", 25_000)),
        False, "partial", 34_000, "daycare",
        "Cataract limit 40,000, then 15%",
        note="Day care surgery completed.",
    ),
    Case(
        "BO04", "both", "FAMILY", "1979-11-30", "2027-01-25", "2027-01-25", *CHEMO,
        None,
        (("Pharmacy", 50_000), ("Consumables", 4_000), ("Doctor visit charges", 6_000)),
        False, "query", 51_000, "daycare",
        "15% of 60,000 leaves 51,000. The printed total is tampered, so it goes to an officer",
        printed_total=90_000, fraud=("total_mismatch",),
    ),
)  # fmt: skip


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size)


def _page(rows: list[tuple[str, ...]], seed: str, photo: bool) -> bytes:
    """Draw rows on a page, then tilt it and add speckle like the client's scans."""
    chance = random.Random(seed)
    page = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(page)
    for index, row in enumerate(rows):
        for text, x in zip(row, (60, 260 if len(row) < 3 else 60, 620), strict=False):
            draw.text((x, 50 + index * 31), text, fill=(20, 20, 20), font=_font(18))
    for _ in range(900):
        spot = (chance.randrange(SIZE[0]), chance.randrange(SIZE[1]))
        page.putpixel(spot, (150, 150, 150))
    tilt = chance.uniform(-2.5, 2.5)
    background = (110, 90, 70) if photo else (245, 245, 245)
    page = page.rotate(tilt, expand=True, fillcolor=background, resample=Image.Resampling.BICUBIC)
    if photo:
        table = Image.new("RGB", (page.width + 160, page.height + 120), background)
        table.paste(page, (80, 60))
        page = table
    buffer = io.BytesIO()
    page.save(buffer, format="JPEG", quality=80)
    return buffer.getvalue()


def _amount(value: int) -> str:
    return f"{value:,}.00"


def render(case: Case) -> list[bytes]:
    """Return the bill, discharge summary and ID card as images."""
    policy = case.policy
    room = "None" if case.room is None else "{} @ Rs {:,}/day x {}".format(*case.room)
    bill = [
        ("Green Valley Hospital",),
        ("FINAL BILL / INVOICE",),
        ("Bill No:", f"GRV/2027/{sum(map(ord, case.id)) * 37}{case.id[-2:]}"),
        ("Bill Date:", case.discharged),
        ("Patient:", policy["member_name"]),
        ("Age / Sex:", f"{policy['age']} / F"),
        ("Policy No:", policy["policy_number"]),
        ("Admitted:", case.admitted),
        ("Discharged:", case.discharged),
        ("Room:", room),
        ("Particulars", "", "Amount (Rs)"),
        *((name, "", _amount(amount)) for name, amount in case.lines),
        ("TOTAL", "", _amount(case.printed_total or case.total)),
    ]
    summary = [
        ("Green Valley Hospital",),
        ("DISCHARGE SUMMARY",),
        ("Name:", policy["member_name"]),
        ("Age:", f"{policy['age']} years"),
        ("Sex:", "F"),
        ("Date of admission:", case.admitted),
        ("Date of discharge:", case.discharged),
        ("Diagnosis:", case.diagnosis),
        ("Procedure:", case.procedure),
        ("Course in hospital:",),
        (f"{case.procedure} done. {case.note}",),
    ]
    card = [
        ("STARR HEALTH INSURANCE",),
        ("Member:", policy["member_name"]),
        ("Policy No:", policy["policy_number"]),
        ("Plan:", f"Starr {policy['plan'].title()}"),
        ("DOB:", policy["date_of_birth"]),
        ("Sum insured:", f"Rs {policy['sum_insured']:,}"),
    ]
    return [
        _page(bill, f"{case.id}-bill", photo=False),
        _page(summary, f"{case.id}-summary", photo=True),
        _page(card, f"{case.id}-card", photo=True),
    ]
