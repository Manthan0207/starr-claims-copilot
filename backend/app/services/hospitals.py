"""Remembers whether a hospital is in Starr's network."""

import re

from psycopg import Connection
from rapidfuzz import fuzz

# High enough to forgive one OCR slip without joining two different hospitals.
SAME_NAME = 94


def _key(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower())


def remember(db: Connection, name: str, network: bool, actor: str) -> None:
    if key := _key(name):
        db.execute(
            "insert into hospitals (key, name, network, set_by) values (%s, %s, %s, %s)"
            " on conflict (key) do update set network = excluded.network,"
            " set_by = excluded.set_by, updated_at = now()",
            (key, name, network, actor),
        )


def network_for(db: Connection, name: str) -> bool | None:
    """Return the known status, or None when no officer has set it."""
    key = _key(name)
    rows = db.execute("select key, network from hospitals").fetchall()
    best = max(rows, key=lambda row: fuzz.ratio(key, row["key"]), default=None)
    if best is None or fuzz.ratio(key, best["key"]) < SAME_NAME:
        return None
    return best["network"]
