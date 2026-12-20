"""Change request of 20 Dec 2026 (release 1.11.2):
1. money received while booking (a booking site or agent such as ECR Villa, cash or UPI at the desk; no payment link):
   staff enter it as an advance of the amount they type or the full amount, and the booking is confirmed at once;
2. a second person still checks the payment on Offline payments; it counts in Accounts after that check, and if the
   money is not there the payment fails and the amount is due again;
3. the booking page bill shows each line before the discount, then the discount (a flat one as an amount)."""
from decimal import Decimal

from tests.booking_helpers import new_mobile, room_ids
from tests.pay_helpers import fresh, staff_view

import pytest

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def _source(client, h, name: str) -> int:
    rows = client.get("/api/staff/booking-sources", headers=h["reservations1"]).json()
    return next(r["id"] for r in rows if r["source_name"] == name)


def _book(client, h, R, **kw):
    body = {**fresh(R), "full_name": "Dec Twenty", "mobile": new_mobile(), "terms_read_to_guest": True,
            "booking_source_id": _source(client, h, "ECR Villa"), **kw}
    return client.post("/api/staff/bookings", json=body, headers=h["reservations1"])


def _payments(client, h, ref):
    return staff_view(client, h, ref)["payment_detail"]["payments"]


def _queue(client, h):
    return client.get("/api/staff/offline-payments", headers=h["accounts1"]).json()


def test_cash_advance_entered_while_booking_confirms_at_once(client, h, R):
    r = _book(client, h, R, payment_option="ADVANCE", advance_amount="1500",
              payment_received={"method": "CASH"})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "CONFIRMED"
    assert D(str(b["price"]["non_refundable"])) == D("1500")
    pays = _payments(client, h, b["reference"])
    assert [(p["method"], D(str(p["amount"])), p["status"]) for p in pays] == [("CASH", D("1500"), "SUCCESS")]
    assert D(str(b["payment_detail"]["amount_paid"])) == D("1500")
    assert not b["payment_detail"]["links"]                       # no payment link for a source without one
    # still to be checked by a second person
    row = next(q for q in _queue(client, h) if q["booking_reference"] == b["reference"])
    assert row["status"] == "SUCCESS" and row["booking_status"] == "CONFIRMED"


def test_full_amount_by_upi_needs_the_reference(client, h, R):
    bad = _book(client, h, R, payment_option="FULL", payment_received={"method": "UPI"})
    assert bad.status_code == 422 and "UPI transaction reference" in bad.text
    ok = _book(client, h, R, payment_option="FULL", payment_received={"method": "UPI", "reference": f"U{new_mobile()}"})
    assert ok.status_code == 201, ok.text
    b = ok.json()
    assert b["status"] == "CONFIRMED" and D(str(b["payment_detail"]["amount_due"])) == 0


def test_second_person_checks_the_payment(client, h, R):
    b = _book(client, h, R, payment_received={"method": "CASH"}).json()
    pid = next(q["id"] for q in _queue(client, h) if q["booking_reference"] == b["reference"])
    same = client.post(f"/api/staff/offline-payments/{pid}/verify", headers=h["reservations1"], json={"approve": True})
    assert same.status_code in (403, 409)                        # not the person who entered it
    ok = client.post(f"/api/staff/offline-payments/{pid}/verify", headers=h["accounts1"], json={"approve": True})
    assert ok.status_code == 200, ok.text
    assert all(q["id"] != pid for q in _queue(client, h))        # checked: off the list
    assert staff_view(client, h, b["reference"])["status"] == "CONFIRMED"


def test_money_not_received_makes_it_due_again(client, h, R):
    b = _book(client, h, R, payment_received={"method": "CASH"}).json()
    pid = next(q["id"] for q in _queue(client, h) if q["booking_reference"] == b["reference"])
    r = client.post(f"/api/staff/offline-payments/{pid}/verify", headers=h["accounts1"], json={"approve": False})
    assert r.status_code == 200, r.text
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "CONFIRMED"                            # the booking stays; the money is due again
    assert D(str(v["payment_detail"]["amount_paid"])) == 0
    assert D(str(v["payment_detail"]["amount_due"])) == D(str(v["price"]["total"]))


def test_held_booking_payment_on_the_booking_page_with_an_amount(client, h, R):
    held = _book(client, h, R).json()                             # no payment entered: dates only held
    assert held["status"] == "PENDING_PAYMENT"
    total = D(str(held["price"]["total"]))
    too_much = client.post(f"/api/staff/bookings/{held['reference']}/offline-payments", headers=h["frontdesk1"],
                           json={"amount": str(total), "method": "CASH", "kind": "ADVANCE"})
    assert too_much.status_code == 422 and "choose Full" in too_much.text
    r = client.post(f"/api/staff/bookings/{held['reference']}/offline-payments", headers=h["frontdesk1"],
                    json={"amount": "1200", "method": "CASH", "kind": "ADVANCE"})
    assert r.status_code == 201, r.text
    assert r.json()["booking_status"] == "CONFIRMED"
    v = staff_view(client, h, held["reference"])
    assert v["status"] == "CONFIRMED" and D(str(v["price"]["non_refundable"])) == D("1200")
    assert D(str(v["payment_detail"]["amount_due"])) == total - D("1200")


def test_booking_page_lines_carry_their_discount(client, h, R):
    r = _book(client, h, R, manual_discount="300", manual_discount_reason="Agent rate")
    assert r.status_code == 201, r.text
    p = r.json()["price"]
    gross = sum(D(str(ln["line_total"])) + D(str(ln["discount_amount"] or 0)) for ln in p["lines"])
    assert sum(D(str(ln["discount_amount"] or 0)) for ln in p["lines"]) == D("300") == D(str(p["discount"]))
    assert gross - D("300") == D(str(p["subtotal"]))             # lines before the discount, less it = subtotal
    assert D(str(p["manual_discount_flat"])) == D("300")
