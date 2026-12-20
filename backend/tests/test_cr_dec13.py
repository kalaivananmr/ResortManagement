"""Change request of 13 Dec 2026: the booking calendars show each day's availability (available green, booked,
in progress, blocked) wherever a booking is made, and the WhatsApp booking form cannot pick a check-in that is
taken."""
from __future__ import annotations

from datetime import date, timedelta

from app.db import SessionLocal
from app.models import Resort
from app.services import chatbot
from tests.booking_helpers import new_mobile
from tests.pay_helpers import fresh_whole
from tests.test_operations import R  # noqa: F401 - R is a fixture
from tests.test_whatsapp import wa


def _day(client, d: str) -> str:
    r = client.get(f"/api/availability?start={d}&days=1")
    assert r.status_code == 200, r.text
    day = r.json()["calendar"][0]
    assert "reference" not in str(day)                   # guests see the status, never a booking reference
    return day["day_status"]


def test_day_status_free_then_in_progress_then_booked_and_blocked(client, h, R):
    s = fresh_whole(2)
    assert _day(client, s["check_in"]) == "FREE"
    mob = new_mobile()
    wa(client, mob, f"{s['check_in']} to {s['check_out']} for 2 adults")
    wa(client, mob, "yes")                                # held: payment awaited
    # the test data lets rooms separately and the chatbot held one room: in progress for that room only
    assert _day(client, s["check_in"]) in ("HELD", "PARTLY")
    with SessionLocal() as db:
        from app.services import inventory
        resort = db.query(Resort).first()
        ci = date.fromisoformat(s["check_in"])
        taken = inventory.busy(db, resort.id, ci, ci + timedelta(days=1))
        rooms = inventory.active_rooms(db, resort.id)
        assert inventory.day_status(ci, [r for r in rooms if r.id in {t["room_id"] for t in taken}], taken) == "HELD"

    b = fresh_whole(1)
    r = client.post("/api/staff/date-blocks", headers=h["admin1"],
                    json={"start_date": b["check_in"], "end_date": b["check_in"], "reason": "Maintenance (test)"})
    assert r.status_code in (200, 201), r.text
    assert _day(client, b["check_in"]) == "BLOCKED"


def test_whatsapp_form_lists_the_taken_nights(client, R):
    s = fresh_whole(2)
    mob = new_mobile()
    wa(client, mob, f"{s['check_in']} to {s['check_out']} for 2 adults")
    wa(client, mob, "yes")
    with SessionLocal() as db:
        resort = db.query(Resort).first()
        data = chatbot.form_data(db, resort)
    ci = date.fromisoformat(s["check_in"])
    assert s["check_in"] in data["unavailable_dates"] and str(ci + timedelta(days=1)) in data["unavailable_dates"]
    assert data["min_date"] <= min(data["unavailable_dates"]) and max(data["unavailable_dates"]) <= data["max_date"]


def test_whole_villa_only_never_shows_some_rooms_free():
    """20 Dec 2026: with rooms not let separately, a day with one room taken is booked, not "Some rooms free"."""
    from types import SimpleNamespace
    from app.services import inventory
    d = date(2027, 2, 9)
    rooms = [SimpleNamespace(id=i) for i in (1, 2, 3)]
    taken = [{"room_id": 1, "start_date": d, "end_date": d + timedelta(days=1), "kind": "BOOKING", "status": "CONFIRMED"}]
    assert inventory.day_status(d, rooms, taken, rooms_separately=True) == "PARTLY"
    assert inventory.day_status(d, rooms, taken, rooms_separately=False) == "BOOKED"
    assert inventory.day_status(d + timedelta(days=1), rooms, taken, rooms_separately=False) == "FREE"
