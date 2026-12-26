"""Compares names while tolerating common OCR slips."""

import re

from rapidfuzz.distance import Levenshtein

# Letters that OCR confuses are mapped to one symbol before comparing.
_CONFUSED = str.maketrans({"l": "i", "1": "i", "j": "i", "0": "o", "5": "s", "v": "u"})
_TITLES = re.compile(r"^(mr|mrs|ms|miss|dr|smt|shri|sri|master|baby)[.\s]+", re.IGNORECASE)


def _key(name: str) -> str:
    name = _TITLES.sub("", name.strip())
    letters = re.sub(r"[^a-z0-9]", "", name.lower())
    # OCR often reads "rn" as "m" and "vv" as "w".
    return letters.replace("rn", "m").replace("vv", "w").translate(_CONFUSED)


def same_person(first: str, second: str, *, loose: bool = False) -> bool:
    left, right = _key(first), _key(second)
    if not left or not right:
        return True
    if left == right:
        return True
    words = (sorted(_key(w) for w in name.split()) for name in (first, second))
    if next(words) == next(words):
        return True
    # Handwriting and names written in Hindi vary more, so one more slip is allowed.
    allowed = 2 if loose and min(len(left), len(right)) >= 8 else 1
    return Levenshtein.distance(left, right) <= allowed
