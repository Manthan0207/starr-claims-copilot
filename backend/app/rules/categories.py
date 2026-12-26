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
        "rmocharges",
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

# Wording that decides the category even with extra words around it. Checked in order.
_KEYWORDS: tuple[tuple[str, str], ...] = (
    (r"^other", OTHER),
    (r"attend[ae]nt.*(diet|food|meal)|(diet|food|meal).*attend[ae]nt", "attendant_diet"),
    (r"attend[ae]nt", "attendant"),
    (r"glove", "gloves"),
    (r"toiletr", "toiletries"),
    (r"admissionkit", "admission_kit"),
    (r"telephone", "telephone"),
    (r"documentation", "documentation"),
    (r"cosmetic", "cosmetic"),
    (r"roomrent|icu(room|bed|rent|charge)", ROOM),
    (
        r"^(ac|nonac|single|twin|double|shared|private|semiprivate|deluxe|general)*(room|ward|bed)",
        ROOM,
    ),
    (r"^nursing(care|charge|fee|service)", "nursing"),
    (r"doctor(s)?(visit|consult|fee)|consultation", "doctor_visit"),
    (r"^ot$|operat(ion|ing)theat", "ot"),
)

_SUMMARY = re.compile(
    r"total$|^(sub|section|gross|net|page|group|grand)?total(amount|charges|bill|billamount)?$"
    r"|^(advance|deposit|balance)(paid|amount|due|received|payable|refund)*$"
)

# Clause 3.2 conditions, matched against text with spaces and punctuation removed.
_SPECIFIC_WAITING: dict[str, str] = {
    "cataract": r"cataract|phacoemuls|nuclearsclerosis|\(h2[56]",
    "inguinal hernia": r"inguinalhernia|\(k40",
    "knee replacement": r"kneereplacement|kneearthroplasty|\btkr\b",
    "hysterectomy": r"hysterectomy",
    "kidney stones": r"(kidney|renal|ureteric|ureteral|ureter)(stone|calcul)|nephrolith|urolith"
    r"|ureteroscopiclithotripsy|\(n20",
}
_ACCIDENT = re.compile(
    r"\b(fracture\w*|accident\w*|injur\w+|trauma\w*|dislocation|burns?|sprain\w*|lacerat\w+"
    r"|(?:dog|snake|animal)\s*bite|fall from\b.*)"
)
_NOT_ACCIDENT = re.compile(r"cerebrovascular|pathological|(kidney|renal|lung|liver)\s*injury")
# Clause 5.2.
_EXCLUDED: dict[str, str] = {
    "cosmetic treatment": r"cosmetic|\(z41",
    "self-inflicted injury": r"selfinflicted|selfharm|suicid|\(x[67]\d|\(x8[0-4]",
}
# English, and the same words written in Hindi.
_DAYCARE_TEXT = re.compile(
    r"day(?:\s*[\-\u2010-\u2015]\s*|\.|\s+)?care"
    r"|\u0921\u0947[\s\-]*\u0915\u0947\u092f\u0930",
    re.IGNORECASE,
)
_NOT_DAYCARE = re.compile(r"(every|holi|\b(not|non)\b\W*(\w+\W+){0,2}|([2-9]|\d\d)\s*)$")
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
    for pattern, category in _KEYWORDS:
        if re.search(pattern, key):
            return category
    # Short words such as "TV charges" are too easily confused with "OT charges".
    cutoff = 82 if len(key) >= 12 else 90
    match = process.extractOne(key, _LOOKUP.keys(), scorer=fuzz.ratio, score_cutoff=cutoff)
    category = _LOOKUP[match[0]] if match else OTHER
    # Only the attendant's food is excluded, not the patient's.
    return OTHER if category == "attendant_diet" and "atten" not in key else category


def is_room(description: str) -> bool:
    return categorise(description) == ROOM


def is_summary(description: str) -> bool:
    """Tell a subtotal, advance or balance from a real charge."""
    return bool(_SUMMARY.search(re.sub(r"[^a-z]", "", description.lower())))


def is_discount(description: str) -> bool:
    return bool(re.search(r"discount|concession|rebate", description, re.IGNORECASE))


def specific_waiting_condition(diagnosis: str, procedure: str) -> str | None:
    text = squash(f"{diagnosis} {procedure}")
    for condition, pattern in _SPECIFIC_WAITING.items():
        if re.search(pattern, text):
            return condition
    return None


def is_cataract(diagnosis: str, procedure: str) -> bool:
    return specific_waiting_condition(diagnosis, procedure) == "cataract"


def treats_both_eyes(diagnosis: str, procedure: str) -> bool:
    return bool(re.search(r"bilateral|botheyes", squash(f"{diagnosis} {procedure}")))


def is_accident(diagnosis: str) -> bool:
    """Trust the printed ICD code, and use the words only when there is no code."""
    if code := re.search(r"\(([A-Z])\d\d", diagnosis):
        return code[1] in "STVW"
    text = diagnosis.lower()
    return bool(_ACCIDENT.search(text)) and not _NOT_ACCIDENT.search(text)


def excluded_treatment(diagnosis: str, procedure: str) -> str | None:
    """Return the clause 5.2 exclusion that applies, if any."""
    text = squash(f"{diagnosis} {procedure}")
    return next((name for name, pattern in _EXCLUDED.items() if re.search(pattern, text)), None)


def mentions_daycare(text: str) -> bool:
    """Look for "day care", but not "everyday care", "5 day care" or "not a day care case"."""
    return any(
        not _NOT_DAYCARE.search(text[: match.start()].lower())
        for match in _DAYCARE_TEXT.finditer(text)
    )


def is_listed_daycare_procedure(diagnosis: str, procedure: str) -> bool:
    return bool(_DAYCARE_PROCEDURES.search(squash(f"{diagnosis} {procedure}")))
