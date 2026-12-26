"""Converts domain objects to and from JSON."""

from dataclasses import asdict
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any

from app.extraction.models import BillItem, DocType, Field, PageData
from app.rules.models import Plan, Policy


def plain(value: Any) -> Any:
    """Make a value safe for JSON. Whole amounts become integers."""
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [plain(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def page_to_json(data: PageData) -> dict[str, Any]:
    return plain(asdict(data))


def page_from_json(raw: dict[str, Any]) -> PageData:
    return PageData(
        doc_type=DocType(raw["doc_type"]),
        fields={
            name: Field(f["value"], tuple(f["box"]), f["confidence"], f["source"])
            for name, f in raw["fields"].items()
        },
        items=tuple(
            BillItem(i["description"], Decimal(str(i["amount"])), tuple(i["box"]), i["confidence"])
            for i in raw["items"]
        ),
    )


def policy_to_json(policy: Policy) -> dict[str, Any]:
    return plain(asdict(policy))


def policy_from_json(raw: dict[str, Any]) -> Policy:
    return Policy(
        **{
            **raw,
            "plan": Plan(raw["plan"]),
            "date_of_birth": date.fromisoformat(raw["date_of_birth"]),
            "first_policy_start": date.fromisoformat(raw["first_policy_start"]),
        }
    )
