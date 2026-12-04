"""Change requests of 4 Dec 2026.

CR-6 room split by configuration: rooms are let separately only when `rooms_bookable_separately` is on;
     otherwise every new booking is for the whole property (villa). Existing bookings keep their rooms.
CR-7 the advance is a flat amount (₹) or a percentage of the total payable.
CR-8 (one age box per guest on the occupancy page and booking form) is a page change, tested in the browser.
"""
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.config_service import EDITABLE_FIELDS
from app.services.pricing import advance_for, round_total
from tests.booking_helpers import TUE, night, room_ids, stay
from tests.pay_helpers import sql

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


@contextmanager
def config(**values):
    """Change the configuration in effect for the test, then put the session values back."""
    cols = ", ".join(values)
    before = sql(f"SELECT id, {cols} FROM resort_app.resort_configuration").mappings().all()
    sets = ", ".join(f"{k} = :{k}" for k in values)
    sql(f"UPDATE resort_app.resort_configuration SET {sets}", **values)
    try:
        yield
    finally:
        for row in before:
            sql(f"UPDATE resort_app.resort_configuration SET {sets} WHERE id = :id", **dict(row))


def quote(client, body):
    r = client.post("/api/quotes", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================ CR-6 room split by configuration

def test_cr6_01_whole_villa_when_rooms_are_not_let_separately(client, R):
    with config(rooms_bookable_separately=False):
        assert client.get("/api/branding").json()["rooms_bookable_separately"] is False
        q = quote(client, stay(night(TUE, 196), rooms=(R["R1"],)))
        assert q["whole_resort"] is True and q["rooms_bookable_separately"] is False
        assert sorted(r["id"] for r in q["rooms"]) == sorted(R.values())
        # No room chosen at all is also the whole property, not an error.
        q2 = quote(client, stay(night(TUE, 196), rooms=()))
        assert q2["whole_resort"] is True


def test_cr6_02_single_rooms_when_the_configuration_allows_it(client, R):
    with config(rooms_bookable_separately=True):
        assert client.get("/api/branding").json()["rooms_bookable_separately"] is True
        q = quote(client, stay(night(TUE, 196), rooms=(R["R1"],)))
        assert q["whole_resort"] is False and [r["id"] for r in q["rooms"]] == [R["R1"]]


def test_cr6_03_existing_booking_keeps_its_rooms_when_re_priced(client, R):
    """A room booked while rooms were let separately is not turned into the whole villa by a date change."""
    from app.auth import get_resort
    from app.db import SessionLocal
    from app.services.pricing import StayRequest, build_quote
    ci = night(TUE, 197)
    with config(rooms_bookable_separately=False), SessionLocal() as db:
        resort = get_resort(db)
        req = StayRequest(check_in=ci, check_out=ci + timedelta(days=1), adults=2, room_ids=[R["R2"]], existing_rooms=True)
        q = build_quote(db, resort, req)
        assert q["whole_resort"] is False and [r["id"] for r in q["rooms"]] == [R["R2"]]


def test_cr6_04_admin_switches_room_split_in_the_configuration(client, h):
    data = client.get("/api/admin/configuration", headers=h["admin1"]).json()
    cur = next(v for v in data["versions"] if v["id"] == data["current_id"])
    body = {k: cur[k] for k in EDITABLE_FIELDS}
    try:
        for flag in (False, True):
            r = client.put(f"/api/admin/configuration/{cur['id']}", json={**body, "rooms_bookable_separately": flag},
                           headers=h["admin1"])
            assert r.status_code == 200, r.text
            assert client.get("/api/branding").json()["rooms_bookable_separately"] is flag
    finally:
        client.put(f"/api/admin/configuration/{cur['id']}", json=body, headers=h["admin1"])


# ================================================================ CR-7 advance: flat or percentage

def test_cr7_01_flat_advance_is_the_amount(client, R):
    with config(advance_type="FLAT", advance_amount=D("1000")):
        q = quote(client, stay(night(TUE, 198), rooms=(R["R1"],)))
        assert D(str(q["advance_amount"])) == D("1000.00")
        assert q["advance_rule"]["type"] == "FLAT"
        assert D(str(q["payment_options"]["ADVANCE"]["balance"])) == D(str(q["total"])) - D("1000")


def test_cr7_02_percentage_advance_is_a_share_of_the_total(client, R):
    with config(advance_type="PERCENT", advance_amount=D("50")):
        q = quote(client, stay(night(TUE, 198), rooms=(R["R1"],)))
        total = D(str(q["total"]))
        expected = round_total(total * D("0.5"), q["rounding_rule"])
        assert D(str(q["advance_amount"])) == expected
        assert D(str(q["non_refundable_amount"])) == expected
        assert D(str(q["payment_options"]["ADVANCE"]["balance"])) == total - expected
        assert q["advance_rule"]["type"] == "PERCENT" and D(str(q["advance_rule"]["value"])) == 50


def test_cr7_03_advance_never_exceeds_the_total():
    cfg = SimpleNamespace(advance_type="FLAT", advance_amount=D("5000"), rounding_rule="NEAREST_10")
    assert advance_for(cfg, D("3200")) == D("3200.00")
    cfg = SimpleNamespace(advance_type="PERCENT", advance_amount=D("100"), rounding_rule="NEAREST_10")
    assert advance_for(cfg, D("3200")) == D("3200.00")
    cfg = SimpleNamespace(advance_type="PERCENT", advance_amount=D("25"), rounding_rule="NEAREST_10")
    assert advance_for(cfg, D("3330")) == D("830.00")      # 832.50 rounded to the nearest ₹10


def test_cr7_04_percentage_must_be_between_0_and_100(client, h):
    data = client.get("/api/admin/configuration", headers=h["admin1"]).json()
    cur = next(v for v in data["versions"] if v["id"] == data["current_id"])
    body = {k: cur[k] for k in EDITABLE_FIELDS}
    for bad in ("150", "0"):
        r = client.put(f"/api/admin/configuration/{cur['id']}",
                       json={**body, "advance_type": "PERCENT", "advance_amount": bad}, headers=h["admin1"])
        assert r.status_code == 422, r.text
        assert "percentage advance" in r.text.lower()
    r = client.put(f"/api/admin/configuration/{cur['id']}",
                   json={**body, "advance_type": "PERCENT", "advance_amount": "30"}, headers=h["admin1"])
    try:
        assert r.status_code == 200, r.text
    finally:
        client.put(f"/api/admin/configuration/{cur['id']}", json=body, headers=h["admin1"])
