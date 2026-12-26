"""Policy wordings by plan and clause number."""

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from app.rules.models import Plan

_FOLDER = Path(__file__).parent


def _load(name: str) -> dict:
    return json.loads((_FOLDER / f"{name}.json").read_text(encoding="utf-8"))


@lru_cache
def clauses_for(plan: Plan, admission: date) -> dict[str, str]:
    """Return the clause texts in force on the admission date."""
    clauses = dict(_load(plan.value.lower())["clauses"])
    amendment = _load("amendment_2027")
    if admission >= date.fromisoformat(amendment["effective_from"]):
        clauses |= amendment["clauses"]
    return clauses


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def is_exact_quote(quote: str, clause_text: str) -> bool:
    """Accept a quote only when it appears word for word in the clause."""
    return len(quote.strip()) >= 8 and _plain(quote) in _plain(clause_text)
