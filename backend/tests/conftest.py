"""Test configuration.

Isolation (decided 29 Nov 2026 after a stalled run): the backend tests use their OWN database,
`resort_test`, created fresh and migrated for every run, so the Docker API used by the browser
tests never touches their data; and the API's background jobs are switched off here - tests run
each job explicitly when they need it. Set before anything imports the app.
"""
import os
import re

_BASE_MIG = os.environ.get("MIGRATION_DATABASE_URL",
                           "postgresql+psycopg://resort_migrator:migrator_dev_pw@localhost:55433/resort")
_BASE_RT = os.environ.get("DATABASE_URL",
                          "postgresql+psycopg://resort_app_runtime:runtime_dev_pw@localhost:55433/resort")
TEST_DB = os.environ.get("TEST_DATABASE_NAME", "resort_test")
os.environ["MIGRATION_DATABASE_URL"] = re.sub(r"/[^/]+$", f"/{TEST_DB}", _BASE_MIG)
os.environ["DATABASE_URL"] = re.sub(r"/[^/]+$", f"/{TEST_DB}", _BASE_RT)
os.environ["HOLD_EXPIRY_INTERVAL_SECONDS"] = "0"     # no background jobs in tests
os.environ["OTP_DEV_ECHO"] = "true"                  # test environment: the API returns the OTP

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402


def _fresh_database() -> None:
    """Drop and recreate the test database, then run every migration on it."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    admin = create_engine(re.sub(r"/[^/]+$", "/postgres", _BASE_MIG), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
    admin.dispose()
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "app" / "migrations"))
    command.upgrade(cfg, "head")


_fresh_database()

from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from tests.idp import get_token  # noqa: E402

assert settings.database_url.endswith(f"/{TEST_DB}") and settings.hold_expiry_interval_seconds == 0


@pytest.fixture(scope="session", autouse=True)
def seed_state():
    """Start from the documented seed data (python -m app.seed --reset) in the test database."""
    from app.seed import main as seed
    seed(reset=True)
    # Booking tests spread their stays over ~44 weeks so they never compete for a room. The decided
    # booking window (120 days) is checked by its own test; widen it for the rest of the session.
    with create_engine(settings.migration_database_url).begin() as c:
        c.execute(text("UPDATE resort_app.resort_configuration SET max_advance_booking_days = 1500, otp_requests_per_ip_per_hour = 1000, holds_per_ip_per_hour = NULL, "
                       "date_change_horizon_value = 36, date_change_horizon_unit = 'MONTHS', "
                       "rooms_bookable_separately = TRUE"))   # CR-6: most tests book single rooms


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session", autouse=True)
def tokens():
    return {u: get_token(u) for u in ("admin1", "reservations1", "frontdesk1", "accounts1", "guest1")}


@pytest.fixture(scope="session")
def h(tokens):
    """Authorization headers per test user."""
    return {u: {"Authorization": f"Bearer {t}"} for u, t in tokens.items()}


@pytest.fixture(scope="session")
def runtime_engine():
    return create_engine(settings.database_url)


@pytest.fixture(scope="session")
def migrator_engine():
    return create_engine(settings.migration_database_url)


@pytest.fixture
def runtime_tx(runtime_engine):
    """Connection as the runtime role inside a transaction that is always rolled back."""
    conn = runtime_engine.connect()
    tx = conn.begin()
    conn.execute(text("SET search_path TO resort_app, public"))
    try:
        yield conn
    finally:
        tx.rollback()
        conn.close()


@pytest.fixture
def current_config(client, h):
    """Current configuration; restored to its original values after the test."""
    data = client.get("/api/admin/configuration", headers=h["admin1"]).json()
    cid = data["current_id"]
    original = next(v for v in data["versions"] if v["id"] == cid)
    yield original
    body = {k: v for k, v in original.items() if k not in ("id", "effective_from", "effective_to")}
    r = client.put(f"/api/admin/configuration/{cid}", json=body, headers=h["admin1"])
    assert r.status_code == 200, r.text


def editable(cfg: dict, **changes) -> dict:
    body = {k: v for k, v in cfg.items() if k not in ("id", "effective_from", "effective_to")}
    body.update(changes)
    return body


# ---------------------------------------------------------------- stall diagnostics
# Every test has a time limit (pytest-timeout, pytest.ini). Shortly before it, this watchdog saves
# the database's view of who is waiting on whom to reports/lock-dump-<test>.txt, so a stall is
# self-explaining instead of an hour of waiting.
LOCK_DUMP_AFTER_SECONDS = 100


@pytest.fixture(autouse=True)
def _stall_watchdog(request):
    import threading
    from pathlib import Path

    def dump():
        out = Path(__file__).resolve().parents[2] / "reports" / f"lock-dump-{request.node.name[:80]}.txt"
        eng = create_engine(settings.migration_database_url)
        with eng.connect() as c:
            act = c.execute(text(
                "SELECT pid, usename, state, wait_event_type, wait_event, now() - xact_start AS xact_age, "
                "pg_blocking_pids(pid) AS blocked_by, left(query, 300) AS query FROM pg_stat_activity "
                "WHERE datname = current_database() ORDER BY xact_start")).all()
            locks = c.execute(text(
                "SELECT l.pid, l.locktype, l.mode, l.granted, c.relname FROM pg_locks l "
                "LEFT JOIN pg_class c ON c.oid = l.relation WHERE NOT l.granted OR l.mode LIKE '%Exclusive%'")).all()
        eng.dispose()
        out.write_text("ACTIVITY\n" + "\n".join(map(str, act)) + "\n\nLOCKS\n" + "\n".join(map(str, locks)),
                       encoding="utf-8")

    timer = threading.Timer(LOCK_DUMP_AFTER_SECONDS, dump)
    timer.daemon = True
    timer.start()
    yield
    timer.cancel()
