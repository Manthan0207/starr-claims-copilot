"""Finds values next to their labels on tilted scans and photos."""

import math
import re
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

from rapidfuzz import fuzz

from app.extraction.models import Box, PageText, TextLine


@dataclass(frozen=True)
class Placed:
    """A text line with its position after the page tilt is removed."""

    line: TextLine
    left: float
    right: float
    middle: float
    height: float


def join_boxes(*boxes: Box) -> Box:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _tilt(items: list[tuple[float, float, float, float]]) -> float:
    """Pick the angle that packs the text into the fewest distinct rows."""

    def spread(angle: float) -> float:
        sine, cosine = math.sin(angle), math.cos(angle)
        rows = sorted(y * cosine - x * sine for x, y, _, _ in items)
        gaps = [b - a for a, b in pairwise(rows)]
        limit = median(h for _, _, _, h in items)
        # Small gaps mean two lines share a row, so they are rewarded.
        return sum(min(gap, limit) ** 0.5 for gap in gaps)

    angles = [math.radians(step / 4) for step in range(-28, 29)]
    return min(angles, key=lambda angle: (round(spread(angle), 3), abs(angle)))


class Layout:
    def __init__(self, page: PageText):
        raw = []
        for line in page.lines:
            left, top, right, bottom = line.box
            raw.append(
                (
                    (left + right) / 2 * page.width,
                    (top + bottom) / 2 * page.height,
                    (right - left) * page.width,
                    (bottom - top) * page.height,
                )
            )
        angle = _tilt(raw) if len(raw) > 3 else 0.0
        sine, cosine = math.sin(angle), math.cos(angle)
        placed = []
        for line, (x, y, width, height) in zip(page.lines, raw, strict=True):
            centre_x, centre_y = x * cosine + y * sine, y * cosine - x * sine
            # A tilted box is taller than its text, so the extra height is removed.
            text_height = max(height - width * abs(math.tan(angle)), height * 0.4)
            placed.append(
                Placed(line, centre_x - width / 2, centre_x + width / 2, centre_y, text_height)
            )
        self.items = sorted(placed, key=lambda item: (item.middle, item.left))
        self.line_height = median(i.height for i in placed) if placed else 0.0

    def right_of(self, label: Placed) -> Placed | None:
        """Return the closest text on the same row, to the right of a label."""
        rows = [
            item
            for item in self.items
            if item is not label
            and item.left > label.left + 5
            and item.right > label.right
            and abs(item.middle - label.middle) < 0.75 * self.line_height
        ]
        return min(rows, key=lambda i: (abs(i.middle - label.middle), i.left), default=None)

    def find(self, *labels: str) -> tuple[str, Box, float] | None:
        """Return the value, box and OCR score for the first label that matches."""
        for label in labels:
            pattern = re.compile(
                r"^\W*"
                + r"\s*".join(re.escape(c) for c in label.replace(" ", ""))
                + r"\s*[:;.]\s*",
                re.IGNORECASE,
            )
            bare = label.replace(" ", "").lower()
            for item in self.items:
                text = item.line.text
                if match := pattern.match(text):
                    rest = text[match.end() :].strip()
                    if rest:
                        return rest, item.line.box, item.line.score
                elif not self._is_label(text, bare):
                    continue
                value = self.right_of(item)
                if value:
                    box = join_boxes(item.line.box, value.line.box)
                    return value.line.text.strip(), box, value.line.score
        return None

    @staticmethod
    def _is_label(text: str, bare: str) -> bool:
        key = re.sub(r"[^a-z]", "", text.lower())
        return len(bare) > 5 and abs(len(key) - len(bare)) <= 1 and fuzz.ratio(key, bare) >= 88
