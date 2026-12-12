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


def test_cr6_04_room_split_cannot_be_switched_on_any_more(client, h):
    """9 Dec 2026: the room-wise split was removed; the villa is booked only as a whole."""
    with config(rooms_bookable_separately=False):   # as on every installation after migration 0018
        data = client.get("/api/admin/configuration", headers=h["admin1"]).json()
        cur = next(v for v in data["versions"] if v["id"] == data["current_id"])
        body = {k: cur[k] for k in EDITABLE_FIELDS}
        r = client.put(f"/api/admin/configuration/{cur['id']}", json={**body, "rooms_bookable_separately": True},
                       headers=h["admin1"])
        assert r.status_code == 422 and "whole villa only" in r.text
        r = client.put(f"/api/admin/configuration/{cur['id']}", json=body, headers=h["admin1"])
        assert r.status_code == 200, r.text
        assert client.get("/api/branding").json()["rooms_bookable_separately"] is False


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


# ================================================================ UPI QR code for a booking (second round)

@pytest.fixture()
def upi_ids():
    before = sql("SELECT upi_ids::text FROM resort_app.resorts").scalar()
    sql("""UPDATE resort_app.resorts SET upi_ids = '[{"upi_id": "lakshmiresort@okhdfc", "label": "Main"},
           {"upi_id": "second@ybl", "label": null}]'::jsonb""")
    yield
    sql("UPDATE resort_app.resorts SET upi_ids = CAST(:v AS jsonb)", v=before)


def _held_booking(client, R, weeks):
    from tests.booking_helpers import guest_token, hold
    token, mobile = guest_token(client)
    r = hold(client, stay(night(TUE, weeks), rooms=(R["R3"],)), token)
    assert r.status_code == 201, r.text
    return r.json()["reference"], mobile


def test_qr_01_made_from_the_main_upi_id_for_the_advance(client, h, R, upi_ids):
    import base64
    from urllib.parse import parse_qs, urlparse
    with config(rooms_bookable_separately=True):
        ref, _ = _held_booking(client, R, 199)
    r = client.get(f"/api/staff/bookings/{ref}/upi-qr", headers=h["reservations1"])
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["upi_id"] == "lakshmiresort@okhdfc"                       # the first (main) UPI ID
    assert base64.b64decode(q["qr_png_base64"])[:8] == b"\x89PNG\r\n\x1a\n"
    link = urlparse(q["upi_link"])
    assert link.scheme == "upi" and link.netloc == "pay"
    p = {k: v[0] for k, v in parse_qs(link.query).items()}
    assert p["pa"] == "lakshmiresort@okhdfc" and p["cu"] == "INR" and p["tn"] == f"Booking {ref}"
    assert D(p["am"]) == D(str(q["amount"])) == D(str(q["default_amount"]))   # a held booking pays its advance
    # Staff can choose another amount, but not more than is due.
    r = client.get(f"/api/staff/bookings/{ref}/upi-qr?amount=500", headers=h["reservations1"])
    assert "am=500.00" in r.json()["upi_link"]
    assert client.get(f"/api/staff/bookings/{ref}/upi-qr?amount=99999999", headers=h["reservations1"]).status_code == 422
    # Guests cannot use the staff endpoint.
    assert client.get(f"/api/staff/bookings/{ref}/upi-qr", headers=h["guest1"]).status_code == 403


def test_qr_02_needs_a_upi_id(client, h, R):
    before = sql("SELECT upi_ids::text FROM resort_app.resorts").scalar()
    sql("UPDATE resort_app.resorts SET upi_ids = '[]'::jsonb")
    try:
        with config(rooms_bookable_separately=True):
            ref, _ = _held_booking(client, R, 200)
        r = client.get(f"/api/staff/bookings/{ref}/upi-qr", headers=h["reservations1"])
        assert r.status_code == 409 and "No UPI ID is set" in r.text
    finally:
        sql("UPDATE resort_app.resorts SET upi_ids = CAST(:v AS jsonb)", v=before)


def test_qr_03_sent_on_whatsapp_only_inside_the_24_hour_window(client, h, R, upi_ids):
    with config(rooms_bookable_separately=True):
        ref, mobile = _held_booking(client, R, 201)
    r = client.post(f"/api/staff/bookings/{ref}/upi-qr/send", json={}, headers=h["reservations1"])
    assert r.status_code == 409 and "24 hours" in r.text
    # The guest writes to the resort on WhatsApp: the window opens and the QR code can be sent.
    assert client.post("/api/sim-whatsapp/send", json={"mobile": mobile, "name": "Test Guest", "text": "Hi"}).status_code == 200
    r = client.post(f"/api/staff/bookings/{ref}/upi-qr/send", json={}, headers=h["reservations1"])
    assert r.status_code == 200, r.text
    row = sql("SELECT message_type, sender, message_text FROM resort_app.whatsapp_messages "
              "WHERE provider_message_id = :m", m=r.json()["message_id"]).one()
    assert row.message_type == "image" and row.sender == "STAFF"
    assert ref in row.message_text and "lakshmiresort@okhdfc" in row.message_text
    assert sql("SELECT count(*) FROM resort_app.audit_logs WHERE action = 'UPI_QR_SENT' AND entity_id = :r",
               r=ref).scalar() == 1
