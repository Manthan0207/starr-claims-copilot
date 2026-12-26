"""Writes the append-only audit trail."""

from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

SYSTEM = "system"


def record(
    db: Connection, action: str, *, claim_id: UUID | str | None, actor: str = SYSTEM, **detail: Any
) -> None:
    db.execute(
        "insert into audit_log (claim_id, claim_ref, actor, action, detail)"
        " values (%s, (select claim_ref from claims where id = %s), %s, %s, %s)",
        (claim_id, claim_id, actor, action, Jsonb(detail)),
    )
