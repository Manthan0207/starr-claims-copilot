"""Cleans OCR text: dates, amounts, names and joined words."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

_ISO = re.compile(r"(20\d\d|19\d\d)\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})")
_DAY_FIRST = re.compile(r"\b(\d{1,2})\s*[-./]\s*(\d{1,2})\s*[-./]\s*((?:19|20)\d\d)")
_MONTH_NAME = re.compile(r"\b(\d{1,2})[\s\-./]*([A-Za-z]{3})[a-z]*[\s\-.,/]*((?:19|20)\d\d)")
_MONTH_FIRST = re.compile(r"\b([A-Za-z]{3})[a-z]*[\s\-./]*(\d{1,2})\s*,\s*((?:19|20)\d\d)")
_AMOUNT = re.compile(r"^(?:rs\.?|inr|\u20b9)?\s*(\d[\d,.\s]*)$", re.IGNORECASE)

# Known diagnoses with their ICD codes, used to repair joined or misread words.
DIAGNOSES: dict[str, str] = {
    "A90": "Dengue fever",
    "A01": "Typhoid fever",
    "J18": "Pneumonia",
    "K35": "Acute appendicitis",
    "S52": "Fracture of radius",
    "H25": "Cataract",
    "N20": "Kidney stones",
    "K40": "Inguinal hernia",
}
_VOCABULARY = frozenset(
    Path(__file__).with_name("vocabulary.txt").read_text(encoding="utf-8").split()
)


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def find_date(text: str) -> date | None:
    text = re.sub(r"(?<=\d)[oO]|[oO](?=\d)", "0", text)
    if match := _ISO.search(text):
        return _make_date(*map(int, match.groups()))
    if match := _DAY_FIRST.search(text):
        day, month, year = map(int, match.groups())
        return _make_date(year, month, day)
    month_name, month_first = _MONTH_NAME.search(text), _MONTH_FIRST.search(text)
    if month_name or month_first:
        if month_name:
            day, name, year = month_name.groups()
        else:
            name, day, year = month_first.groups()
        try:
            month = datetime.strptime(name.title(), "%b").month
        except ValueError:
            return None
        return _make_date(int(year), month, int(day))
    return None


def find_amount(text: str) -> Decimal | None:
    """Read an amount, allowing commas and full stops to be swapped by OCR."""
    match = _AMOUNT.match(text.strip().rstrip("/-"))
    if not match:
        return None
    compact = re.sub(r"\s", "", match[1]).rstrip(".,")
    paise = re.search(r"[.,](\d\d)$", compact)
    whole = re.sub(r"\D", "", compact[: paise.start()] if paise else compact)
    try:
        return Decimal(f"{whole}.{paise[1]}" if paise else whole)
    except InvalidOperation:
        return None


def split_name(text: str) -> str:
    """Restore the space in names such as 'RekhaRao'."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z.' ]", " ", text)).strip(" .")


def split_words(text: str) -> str:
    """Restore spaces between known medical words that OCR joined."""
    text = re.sub(r"(?<=[A-Za-z])[.\-](?=[A-Za-z0-9])", " ", text)
    text = re.sub(r"[l1I]OL\b", "IOL", text)
    return " ".join(_split_token(token) for token in text.split())


def _split_token(token: str) -> str:
    core = token.strip(".,:;")
    lowered = core.lower()
    if not core.isalpha() or lowered in _VOCABULARY:
        return core
    # best[i] holds the fewest known words that spell the first i letters.
    best: list[list[str] | None] = [[]] + [None] * len(lowered)
    for end in range(1, len(lowered) + 1):
        for start in range(end):
            prefix = best[start]
            if prefix is None or lowered[start:end] not in _VOCABULARY:
                continue
            candidate = [*prefix, core[start:end]]
            if best[end] is None or len(candidate) < len(best[end]):
                best[end] = candidate
    return " ".join(best[-1]) if best[-1] else core


def clean_diagnosis(raw: str) -> tuple[str, str]:
    """Return the readable diagnosis and its ICD code when printed."""
    code_match = re.search(r"\(?\s*([A-TV-Z])\s*(\d\d)(?:\.(\d))?\s*\)?\s*$", raw)
    code = ""
    name = raw
    if code_match:
        code = code_match[1] + code_match[2] + (f".{code_match[3]}" if code_match[3] else "")
        name = raw[: code_match.start()]
    else:
        name = re.sub(r"\(.*$", "", raw)
    # OCR also drops the spaces around numbers, as in "Type2diabetes".
    name = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z]{3})", " ", name)
    name = split_words(name).strip(" .,(")
    known = DIAGNOSES.get(code[:3]) if code else None
    squashed = re.sub(r"[^a-z]", "", name.lower())
    for candidate in DIAGNOSES.values():
        if re.sub(r"[^a-z]", "", candidate.lower()) == squashed:
            return candidate, code
    if known and not name:
        return known, code
    return (name[:1].upper() + name[1:]), code
