import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.config import settings

settings.otp_dev_echo = True  # test environment: the API returns the OTP so tests can enter it
from app.main import app  # noqa: E402
from tests.idp import get_token


@pytest.fixture(scope="session", autouse=True)
def seed_state():
    """Start from the documented seed data (python -m app.seed --reset)."""
    from app.seed import main as seed
    seed(reset=True)
    # Booking tests spread their stays over ~44 weeks so they never compete for a room. The decided
    # booking window (120 days) is checked by its own test; widen it for the rest of the session.
    with create_engine(settings.migration_database_url).begin() as c:
        c.execute(text("UPDATE resort_app.resort_configuration SET max_advance_booking_days = 400, otp_requests_per_ip_per_hour = 1000, holds_per_ip_per_hour = NULL"))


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
