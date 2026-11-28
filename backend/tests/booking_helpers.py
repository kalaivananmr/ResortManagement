"""Helpers for Phase 2 booking tests: dates, unique guests and OTP sign-in."""
import itertools
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

_mobiles = itertools.count(1)


def resort_today() -> date:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def night(dow: int, weeks: int) -> date:
    """A date with PostgreSQL day number `dow` (0 = Sunday ... 6 = Saturday), `weeks` weeks out.
    Each test uses its own `weeks` value so tests never compete for the same room and night."""
    # Start after the seeded festival period so ordinary tests get ordinary rates.
    from app.seed import FESTIVAL
    base = max(resort_today(), FESTIVAL[3] + timedelta(days=3))
    d = base + timedelta(days=7 * weeks)
    while d.isoweekday() % 7 != dow:
        d += timedelta(days=1)
    return d


TUE, THU, FRI, SAT = 2, 4, 5, 6


def new_mobile() -> str:
    return f"+9190{next(_mobiles):08d}"


def guest_token(client, mobile: str | None = None) -> tuple[str, str]:
    mobile = mobile or new_mobile()
    r = client.post("/api/auth/otp/request", json={"mobile": mobile})
    assert r.status_code == 200, r.text
    v = client.post("/api/auth/otp/verify", json={"mobile": mobile, "code": r.json()["dev_code"]})
    assert v.status_code == 200, v.text
    return v.json()["guest_token"], mobile


def stay(check_in: date, nights: int = 1, rooms=(1,), adults: int = 2, child_ages=(), whole=False) -> dict:
    return {"check_in": str(check_in), "check_out": str(check_in + timedelta(days=nights)),
            "room_ids": list(rooms), "whole_resort": whole, "adults": adults, "child_ages": list(child_ages)}


def hold(client, body: dict, token: str | None = None, **extra):
    token = token or guest_token(client)[0]
    return client.post("/api/holds", json={**body, "full_name": "Test Guest", "accept_terms": True, **extra},
                       headers={"X-Guest-Token": token})


def room_ids(client) -> dict[str, int]:
    return {r["code"]: r["id"] for r in client.get("/api/rooms").json()}
