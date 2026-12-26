"""Starts a private Postgres server for the integration tests."""

import os

os.environ.update(
    DATABASE_URL="postgresql://unused",
    APP_SECRET="only-for-tests-0123456789-abcdefgh",
    ENABLE_EVAL_HOOK="true",
    WORKER_MODE="none",
    STORAGE_BACKEND="local",
    GEMINI_API_KEY="",
    CORE_PASSWORD="test",
    PUBLIC_URL="",
)

import pytest

from app import db as database
from app.config import get_settings
from app.services import core_link, storage


@pytest.fixture(scope="session")
def _server(tmp_path_factory):
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        yield url
        return
    pgserver = pytest.importorskip("pixeltable_pgserver")
    server = pgserver.get_server(tmp_path_factory.mktemp("pg"), cleanup_mode="stop")
    yield server.get_uri()
    server.cleanup()


@pytest.fixture(scope="session")
def _database(_server, tmp_path_factory):
    os.environ["DATABASE_URL"] = _server
    os.environ["LOCAL_STORAGE_DIR"] = str(tmp_path_factory.mktemp("files"))
    for cached in (get_settings, database.get_pool, storage.get_storage, core_link.get_core):
        cached.cache_clear()
    database.migrate()
    yield
    database.get_pool().close()


@pytest.fixture
def db(_database):
    """Give each test empty tables."""
    with database.transaction() as connection:
        connection.execute(
            "truncate users, claims, page_cache, policies, core_sessions, jobs, step_timings,"
            " llm_calls, hospitals, login_failures cascade"
        )
    return database.transaction
