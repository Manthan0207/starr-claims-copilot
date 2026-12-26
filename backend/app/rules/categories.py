"""Maps bill wording and medical terms to policy categories."""

import re

from rapidfuzz import fuzz, process

ROOM = "room_rent"
OTHER = "other"

PROPORTIONATE = frozenset({"nursing", "doctor_visit", "surgeon", "anaesthetist", "ot"})
NON_PAYABLE = frozenset(
    {
        "admission_kit",
        "toiletries",
        "attendant",
        "documentation",
        "gloves",
        "attendant_diet",
        "telephone",
        "cosmetic",
    }
)

_WORDING: dict[str, tuple[str, ...]] = {
    ROOM: ("roomrent", "roomcharges", "icucharges", "icurent", "bedcharges", "wardcharges"),
    "nursing": ("nursingcharges", "nursing"),
    "doctor_visit": (
        "doctorvisitcharges",
        "doctorfees",
        "consultationcharges",
        "consultantfees",
        "physicianvisit",
    ),
    "surgeon": ("surgeonfees", "surgeoncharges", "surgerycharges"),
    "anaesthetist": ("anaesthetistfees", "anesthetistfees", "anaesthesiacharges"),
    "ot": ("otcharges", "operationtheatrecharges", "theatrecharges"),
    "pharmacy": ("pharmacy", "medicines", "drugs"),
    "implants": ("implants", "implant", "intraocularlens"),
    "consumables": ("consumables", "surgicalconsumables", "disposables"),
    "diagnostics": ("diagnostics", "laboratorycharges", "investigations", "radiology"),
    "admission_kit": ("admissionkit",),
    "toiletries": ("toiletries",),
    "attendant": ("attendantcharges",),
    "documentation": ("documentationcharges",),
    "gloves": ("gloves",),
    "attendant_diet": ("dietchargesforattendant", "attendantdietcharges"),
    "telephone": ("telephonecharges", "phonecharges"),
    "cosmetic": ("cosmeticcharges", "cosmetics"),
}
_LOOKUP = {word: category for category, words in _WORDING.items() for word in words}

# Clause 3.2 conditions, matched against text with spaces and punctuation removed.
_SPECIFIC_WAITING: dict[str, str] = {
    "cataract": r"cataract|phacoemuls|\(h2[56]",
    "inguinal hernia": r"inguinalhernia|herniarepair|hernioplasty|\(k40",
    "knee replacement": r"kneereplacement|kneearthroplasty",
    "hysterectomy": r"hysterectomy",
    "kidney stones": r"kidneystone|renalcalcul|uretericcalcul|nephrolith|lithotripsy|\(n20",
}
_ACCIDENT = re.compile(r"fracture|accident|injury|trauma|dislocation|burns?\b|\([st]\d\d")
# English, and the same words written in Hindi.
_DAYCARE_TEXT = re.compile(
    r"day[\s\-\u2010-\u2015]*care|\u0921\u0947[\s\-]*\u0915\u0947\u092f\u0930", re.IGNORECASE
)
_DAYCARE_PROCEDURES = re.compile(
    r"cataract|phacoemuls|dialysis|chemotherap|lithotripsy|kidneystone|tonsillectomy|endoscop|colonoscop"
)


def squash(text: str) -> str:
    """Lowercase and drop spacing, because OCR often joins words."""
    return re.sub(r"[^a-z0-9(]", "", text.lower())


def categorise(description: str) -> str:
    key = squash(description).replace("(", "")
    if key in _LOOKUP:
        return _LOOKUP[key]
    match = process.extractOne(key, _LOOKUP.keys(), scorer=fuzz.ratio, score_cutoff=82)
    return _LOOKUP[match[0]] if match else OTHER


def specific_waiting_condition(diagnosis: str, procedure: str) -> str | None:
    text = squash(f"{diagnosis} {procedure}")
    for condition, pattern in _SPECIFIC_WAITING.items():
        if re.search(pattern, text):
            return condition
    return None


def is_cataract(diagnosis: str, procedure: str) -> bool:
    return specific_waiting_condition(diagnosis, procedure) == "cataract"


def is_accident(diagnosis: str) -> bool:
    return bool(_ACCIDENT.search(squash(diagnosis)))


def mentions_daycare(text: str) -> bool:
    return bool(_DAYCARE_TEXT.search(text))


def is_listed_daycare_procedure(diagnosis: str, procedure: str) -> bool:
    return bool(_DAYCARE_PROCEDURES.search(squash(f"{diagnosis} {procedure}")))
