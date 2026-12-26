"""Data passed between OCR, parsing and claim assembly."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum


class DocType(StrEnum):
    BILL = "bill"
    DISCHARGE = "discharge"
    PRESCRIPTION = "prescription"
    ID_CARD = "id"
    LAB = "lab"
    OTHER = "other"


# Left, top, right and bottom as fractions of the page size.
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class TextLine:
    text: str
    box: Box
    score: float


@dataclass(frozen=True)
class PageText:
    lines: tuple[TextLine, ...]
    width: int
    height: int
    rotation: int = 0

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


@dataclass(frozen=True)
class Field:
    value: str
    box: Box
    confidence: float
    source: str = "ocr"


@dataclass(frozen=True)
class BillItem:
    description: str
    amount: Decimal
    box: Box
    confidence: float


@dataclass(frozen=True)
class PageData:
    doc_type: DocType
    fields: dict[str, Field] = field(default_factory=dict)
    items: tuple[BillItem, ...] = ()

    def get(self, name: str) -> str | None:
        found = self.fields.get(name)
        return found.value if found else None

    def day(self, name: str) -> date | None:
        value = self.get(name)
        return date.fromisoformat(value) if value else None

    def number(self, name: str) -> Decimal | None:
        value = self.get(name)
        return Decimal(value) if value else None
