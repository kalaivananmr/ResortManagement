"""Helpers for Phase 3 payment tests (Razorpay simulator, in-process)."""
import itertools
from datetime import timedelta

from sqlalchemy import create_engine, text

from app.config import settings
from app.services import gateway as gw
from tests.booking_helpers import guest_token, night

_slots = itertools.count()
_mig = create_engine(settings.migration_database_url)


def fresh(rooms: dict, nights: int = 1) -> dict:
    """A free one-room stay no other test uses: days from week 45 onwards, rooms in turn."""
    n = next(_slots)
    start = night(0, 45) + timedelta(days=(n // 3) * 4)        # fixed stride: stays of up to 3 nights never overlap
    room = [rooms["R1"], rooms["R2"], rooms["R3"]][n % 3]
    return {"check_in": str(start), "check_out": str(start + timedelta(days=nights)), "room_ids": [room],
            "whole_resort": False, "adults": 2, "child_ages": []}


def fresh_whole(nights: int = 1) -> dict:
    """Dates on which no other test books any room (all three slots of one date block), for whole-villa stays."""
    n = next(_slots)
    while n % 3:
        n = next(_slots)
    next(_slots), next(_slots)
    start = night(0, 45) + timedelta(days=(n // 3) * 4)
    return {"check_in": str(start), "check_out": str(start + timedelta(days=nights)), "room_ids": [],
            "whole_resort": True, "adults": 2, "child_ages": []}


def web_hold(client, stay: dict, token: str | None = None) -> tuple[dict, str]:
    token = token or guest_token(client)[0]
    r = client.post("/api/holds", json={**stay, "full_name": "Pay Guest", "email": "pay.guest@example.com",
                                        "accept_terms": True}, headers={"X-Guest-Token": token})
    assert r.status_code == 201, (r.text, stay)
    return r.json(), token


def start(client, ref: str, token: str, option: str = "ADVANCE") -> dict:
    r = client.post(f"/api/bookings/{ref}/payments", json={"option": option}, headers={"X-Guest-Token": token})
    assert r.status_code == 200, r.text
    return r.json()


def order_id(start_resp: dict) -> str:
    return start_resp["checkout"]["url"].split("/checkout/")[1].split("?")[0]


def pay(obj_id: str, **kw) -> dict:
    return gw.simulator().pay(obj_id, **kw)


def sql(q: str, **params):
    with _mig.begin() as c:
        return c.execute(text(q), params)


def scalar(q: str, **params):
    with _mig.connect() as c:
        return c.execute(text(q), params).scalar()


def expire_hold(ref: str) -> None:
    sql("UPDATE resort_app.inventory_allocations SET hold_expires_at = now() - interval '1 second' WHERE id = "
        "(SELECT inventory_allocation_id FROM resort_app.bookings WHERE booking_reference = :r)", r=ref)


def end_stay(ref: str) -> None:
    """Test time travel: the stay ended yesterday (so check-out has happened)."""
    shift = scalar("SELECT ((now() AT TIME ZONE 'Asia/Kolkata')::date - 1) - check_out FROM resort_app.bookings WHERE booking_reference = :r",
                   r=ref)
    sql("UPDATE resort_app.booking_price_lines SET service_date = service_date + :s WHERE booking_id = "
        "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", s=shift, r=ref)
    sql("UPDATE resort_app.bookings SET check_in = check_in + :s, check_out = check_out + :s "
        "WHERE booking_reference = :r", s=shift, r=ref)


def staff_view(client, h, ref: str, who: str = "reservations1") -> dict:
    r = client.get(f"/api/staff/bookings/{ref}", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()
