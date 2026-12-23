"""Change request of 23 Dec 2026:
1. check-in asks for one guest's name and photo ID; more guests are optional (added by the front desk if wanted);
2. a corporate day outing is one day: shown, billed and run as that day; the next day appears nowhere and stays free;
3. the bill shows each line at its original amount, then the discount, then the subtotal after the discount
   (the invoice keeps the per-line discount for that)."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.booking_helpers import new_mobile, room_ids

from tests.pay_helpers import fresh, fresh_whole, sql, staff_view
from tests.test_cr_dec08 import corporate  # noqa: F401 - fixture
from tests.test_operations import arrive, booked

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def _check_in(client, h, ref, guests):
    return client.post(f"/api/staff/bookings/{ref}/check-in", headers=h["frontdesk1"], json={"guests": guests})


# ---------------------------------------------------------------- 1. one guest's ID at check-in

def test_check_in_needs_one_guest_with_photo_id_only(client, h, R):
    ref = booked(client, R, "FULL", {**fresh(R, 2), "adults": 3, "child_ages": [6]})
    arrive(ref)
    rows = staff_view(client, h, ref, "frontdesk1")["guest_rows"]
    assert len(rows) == 4
    none = _check_in(client, h, ref, [{"guest_id": rows[0]["id"], "name": "Asha"}])     # no photo ID
    assert none.status_code == 422 and "at least one guest" in none.text
    ok = _check_in(client, h, ref, [{"guest_id": rows[0]["id"], "name": "Asha", "id_type": "AADHAAR",
                                     "id_number": "1111 2222 3333"}])
    assert ok.status_code == 200, ok.text
    v = staff_view(client, h, ref, "frontdesk1")
    assert v["status"] == "CHECKED_IN"
    with_id = [g for g in v["guest_rows"] if g["id_number"]]
    assert [(g["name"], g["id_type"]) for g in with_id] == [("Asha", "AADHAAR")]


def test_more_guests_can_be_added_and_an_id_type_needs_its_number(client, h, R):
    ref = booked(client, R, "FULL", {**fresh(R, 2), "adults": 2})
    arrive(ref)
    a, b = staff_view(client, h, ref, "frontdesk1")["guest_rows"]
    first = {"guest_id": a["id"], "name": "Asha", "id_type": "AADHAAR", "id_number": "1111 2222 3333"}
    bad = _check_in(client, h, ref, [first, {"guest_id": b["id"], "name": "Ravi", "id_type": "PASSPORT"}])
    assert bad.status_code == 422 and "ID number" in bad.text
    ok = _check_in(client, h, ref, [first, {"guest_id": b["id"], "name": "Ravi", "id_type": "PASSPORT",
                                            "id_number": "P1234567"}])
    assert ok.status_code == 200, ok.text
    names = {g["name"] for g in staff_view(client, h, ref, "frontdesk1")["guest_rows"]}
    assert names == {"Asha", "Ravi"}


# ---------------------------------------------------------------- 2. corporate day outing is one day

def _corporate_today(client, h, persons=20):
    """A corporate outing booked by staff with the full amount in cash, moved to today."""
    day = date.fromisoformat(fresh_whole()["check_in"])
    src = next(s["id"] for s in client.get("/api/staff/booking-sources", headers=h["reservations1"]).json()
               if s["source_name"] == "Walk-in")
    r = client.post("/api/staff/bookings", headers=h["reservations1"], json={
        "check_in": str(day), "check_out": str(day + timedelta(days=1)), "adults": persons, "child_ages": [],
        "room_ids": [], "whole_resort": True, "package": "CORPORATE", "full_name": "Dec Twentythree",
        "mobile": new_mobile(), "terms_read_to_guest": True, "booking_source_id": src,
        "manual_discount": "3000", "manual_discount_reason": "Corporate group",
        "payment_option": "FULL", "payment_received": {"method": "CASH"}})
    assert r.status_code == 201, r.text
    ref = r.json()["reference"]
    arrive(ref, 0)
    return ref


def test_corporate_booking_is_shown_as_one_day(client, h, corporate):  # noqa: F811
    ref = _corporate_today(client, h)
    v = staff_view(client, h, ref)
    assert v["check_out"] == v["check_in"] and v["nights"] == 0
    meals = client.get(f"/api/staff/bookings/{ref}/meals", headers=h["reservations1"]).json()
    assert [d["date"] for d in meals["days"]] == [v["check_in"]]                       # no meals on the next day
    # receipts and the payment page show the day itself
    pay = v["payment_detail"]["payments"][0]
    rc = client.get(f"/api/staff/bookings/{ref}/receipts/{pay['id']}", headers=h["reservations1"]).json()
    assert rc["booking"]["check_out"] == v["check_in"] and rc["booking"]["package"] == "CORPORATE"
    st = client.get(f"/api/booking-status/{ref}").json()
    assert st["check_out"] == v["check_in"]
    # the front desk shows the day, and the bookings list too
    fd = client.get("/api/staff/front-desk", headers=h["frontdesk1"]).json()
    row = next(x for x in fd["arrivals"] if x["reference"] == ref)
    assert row["check_out"] == row["check_in"]
    listed = next(x for x in client.get("/api/staff/bookings", headers=h["reservations1"]).json()
                  if x["reference"] == ref)
    assert listed["check_out"] == listed["check_in"]
    # messages to the guest name only the day
    bodies = [b for (b,) in sql("SELECT n.payload->>'body' FROM resort_app.notifications n JOIN resort_app.bookings b "
                                "ON b.id = n.booking_id WHERE b.booking_reference = :r", r=ref).all()]
    nxt = date.fromisoformat(v["check_in"]) + timedelta(days=1)
    assert bodies and not any(f"{nxt:%d %b}" in (b or "") for b in bodies)


def test_corporate_late_check_out_is_on_the_day_and_the_invoice_is_issued_that_day(client, h, corporate):  # noqa: F811
    ref = _corporate_today(client, h)
    late = client.post(f"/api/staff/bookings/{ref}/late-check-out", headers=h["frontdesk1"], json={})
    assert late.status_code == 200, late.text
    v = staff_view(client, h, ref)
    line = next(ln for ln in v["price"]["lines"] if ln["line_type"] == "LATE_CHECKOUT")
    assert line["service_date"] == v["check_in"] and "after 6:00 PM" in line["description"]
    # the extra charge is due on the outing day, not the next day
    due = sql("SELECT max((s.due_at AT TIME ZONE 'Asia/Kolkata')::date) FROM resort_app.booking_payment_schedule s "
              "JOIN resort_app.bookings b ON b.id = s.booking_id WHERE b.booking_reference = :r "
              "AND s.payment_component = 'ADDITIONAL'", r=ref).scalar()
    assert str(due) == v["check_in"]
    inv = client.post(f"/api/staff/bookings/{ref}/invoice", headers=h["accounts1"], json={})
    assert inv.status_code in (200, 201), inv.text                                     # on the outing day itself
    stay = inv.json()["details"]["stay"] if "details" in inv.json() else None
    row = sql("SELECT i.tax_breakdown FROM resort_app.invoices i JOIN resort_app.bookings b ON b.id = i.booking_id "
              "WHERE b.booking_reference = :r", r=ref).scalar()
    stay = stay or row["stay"]
    assert stay["check_out"] == stay["check_in"] == v["check_in"] and stay["nights"] == 0
    assert stay["package"] == "CORPORATE"
    # 3. the per-line discount is kept so the bill shows the original amount, the discount, then the subtotal
    lines = row["lines"]
    gross = sum(D(ln["amount"]) + D(ln["discount"]) for ln in lines)
    assert D(row["discount_total"]) == D("3000")
    assert gross - D(row["discount_total"]) == D(row["subtotal"])
    from app.db import SessionLocal
    from app.services import pdfs
    inv_id = sql("SELECT i.id FROM resort_app.invoices i JOIN resort_app.bookings b ON b.id = i.booking_id "
                 "WHERE b.booking_reference = :r", r=ref).scalar()
    with SessionLocal() as db:
        data, name = pdfs.invoice_pdf(db, inv_id)
    assert data[:4] == b"%PDF" and name.startswith("Invoice-")


def test_the_day_after_a_corporate_outing_is_free(client, h, R, corporate):  # noqa: F811
    ref = _corporate_today(client, h)
    v = staff_view(client, h, ref)
    nxt = date.fromisoformat(v["check_in"]) + timedelta(days=1)
    cal = client.get(f"/api/availability?start={nxt}&days=1").json()["calendar"][0]
    # nothing of this booking is on the next day (other tests' data aside, the outing does not block it)
    blocking = sql("SELECT count(*) FROM resort_app.bookings b WHERE b.booking_reference = :r "
                   "AND b.check_in <= :d AND b.check_out > :d", r=ref, d=nxt).scalar()
    assert blocking == 0 and cal["date"] == str(nxt)
