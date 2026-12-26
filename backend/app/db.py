"""Database access and migrations."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


@lru_cache
def get_pool() -> ConnectionPool:
    pool = ConnectionPool(
        get_settings().database_url.get_secret_value(),
        min_size=0,
        max_size=6,
        max_idle=60,
        timeout=20,
        check=ConnectionPool.check_connection,
        # Prepared statements do not work with Supabase's transaction pooler.
        kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 10},
        open=False,
    )
    pool.open()
    return pool


@contextmanager
def transaction() -> Iterator[Connection[DictRow]]:
    """Commit on success and roll back on error."""
    with get_pool().connection() as connection:
        yield connection


def migrate() -> list[str]:
    """Apply new SQL files in order. Safe to run on every start."""
    applied = []
    with transaction() as db:
        db.execute("select pg_advisory_xact_lock(727401)")
        db.execute(
            "create table if not exists schema_migrations"
            " (name text primary key, applied_at timestamptz not null default now())"
        )
        db.execute("alter table schema_migrations enable row level security")
        done = {row["name"] for row in db.execute("select name from schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            db.execute(path.read_text(encoding="utf-8"))
            db.execute("insert into schema_migrations (name) values (%s)", (path.name,))
            applied.append(path.name)
    return applied
