"""Change request of 18 Dec 2026 (release 1.11.0):
1. the staff discount box takes "10%" (a percentage) or "1000" (a flat amount);
2. the advance is editable on a staff booking (default: the resort's advance setting);
3. at check-in the name of every guest (children too) is captured; photo ID stays mandatory for adults;
4. booking sources (mode of booking) kept by the administrator and listed on the booking page;
5. the security deposit can be taken at booking or check-in and is refunded after check-out in cash or by UPI."""
from decimal import Decimal

import pytest

from app.routers.staff import parse_discount
from tests.booking_helpers import new_mobile, room_ids
from tests.pay_helpers import fresh, staff_view
from tests.test_operations import arrive, booked, check_in

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def amt(x) -> Decimal:
    return D(str(x))


def _hold(client, h, R, **kw):
    body = {**fresh(R), "full_name": "Dec Eighteen", "mobile": new_mobile(), "channel": "VOICE",
            "terms_read_to_guest": True, **kw}
    return client.post("/api/staff/bookings", json=body, headers=h["reservations1"])


# ---------------------------------------------------------------- 1. discount as % or flat amount

def test_discount_text_is_a_percentage_with_the_sign_and_an_amount_without():
    assert parse_discount("10%") == (D("10.00"), None)
    assert parse_discount(" 7.5 % ") == (D("7.50"), None)
    assert parse_discount("1000") == (None, D("1000.00"))
    assert parse_discount("₹1,500") == (None, D("1500.00"))
    assert parse_discount("") == (None, None)
    assert parse_discount("150%") == (D("150.00"), None)   # the limit is the configuration's, checked with the price
    for bad in ("abc", "0", "-5"):
        with pytest.raises(Exception):
            parse_discount(bad)


def test_flat_and_percentage_discounts_on_a_staff_quote(client, h, R):
    stay = fresh(R)
    base = client.post("/api/staff/quotes", json=stay, headers=h["reservations1"]).json()
    flat = client.post("/api/staff/quotes", json={**stay, "manual_discount": "300", "manual_discount_reason": "Regular"},
                       headers=h["reservations1"])
    assert flat.status_code == 200, flat.text
    assert amt(flat.json()["discount_total"]) == D("300")
    assert "Manual discount ₹300" in flat.json()["discount"]["name"]
    pct = client.post("/api/staff/quotes", json={**stay, "manual_discount": "5%", "manual_discount_reason": "Regular"},
                      headers=h["reservations1"]).json()
    stay_value = sum(amt(ln["line_total"]) + amt(ln.get("discount_amount") or 0) for ln in pct["lines"]
                     if ln["line_type"] != "FOOD")
    assert amt(pct["discount_total"]) == (stay_value * D("0.05")).quantize(D("0.01"))
    assert amt(base["discount_total"]) == 0


def test_flat_discount_is_capped_like_a_percentage(client, h, R):
    """The administrator's maximum (10% in the test seed) applies to a flat amount as a share of the stay."""
    r = client.post("/api/staff/quotes", json={**fresh(R), "manual_discount": "900000", "manual_discount_reason": "x"},
                    headers=h["reservations1"])
    assert r.status_code in (409, 422) and "at most 10%" in r.text


def test_percentage_above_the_configured_maximum_names_the_maximum(client, h, R):
    """20 Dec 2026: the maximum comes from Resort configuration (10% in the test seed), not a fixed 100."""
    for raw in ("15%", "150%"):
        r = client.post("/api/staff/quotes", json={**fresh(R), "manual_discount": raw, "manual_discount_reason": "x"},
                        headers=h["reservations1"])
        assert r.status_code in (409, 422) and "at most 10%" in r.text, r.text
        assert "less than or equal to 100" not in r.text


def test_old_discount_field_takes_a_percentage_or_an_amount(client, h, R):
    """20 Dec 2026: a page kept from before 1.11.0 sends manual_discount_percent; 1000 there is no longer refused
    with "Input should be less than or equal to 100": a number above 100 is a flat amount, "5%" or 5 a percentage."""
    stay = fresh(R)
    flat = client.post("/api/staff/quotes", json={**stay, "manual_discount_percent": 300, "manual_discount_reason": "Old"},
                       headers=h["reservations1"])
    assert flat.status_code == 200, flat.text
    assert amt(flat.json()["discount_total"]) == D("300")
    for v in (5, "5", "5%"):
        pct = client.post("/api/staff/quotes", json={**stay, "manual_discount_percent": v, "manual_discount_reason": "Old"},
                          headers=h["reservations1"])
        assert pct.status_code == 200, pct.text
        assert "Manual discount 5%" in pct.json()["discount"]["name"]
    big = client.post("/api/staff/quotes", json={**stay, "manual_discount_percent": 1000, "manual_discount_reason": "Old"},
                      headers=h["reservations1"])
    assert "less than or equal to 100" not in big.text
    assert big.status_code == 200 or "at most 10%" in big.text, big.text


def test_flat_discount_is_kept_on_the_booking(client, h, R):
    r = _hold(client, h, R, manual_discount="300", manual_discount_reason="Repeat guest")
    assert r.status_code == 201, r.text
    b = r.json()
    assert amt(b["price"]["discount"]) == D("300") and amt(b["price"]["manual_discount_flat"]) == D("300")


# ---------------------------------------------------------------- 2. editable advance

def test_staff_can_change_the_advance(client, h, R):
    r = _hold(client, h, R, payment_option="ADVANCE", advance_amount="2500")
    assert r.status_code == 201, r.text
    b = r.json()
    assert amt(b["price"]["non_refundable"]) == D("2500")
    assert amt(b["payment_detail"]["links"][0]["amount"]) == D("2500")        # the link asks for the new advance


def test_advance_cannot_exceed_the_total(client, h, R):
    r = _hold(client, h, R, payment_option="ADVANCE", advance_amount="99999999")
    assert r.status_code == 422 and "more than the total" in r.text


def test_default_advance_is_the_setting(client, h, R):
    b = _hold(client, h, R, payment_option="ADVANCE").json()
    q = client.post("/api/staff/quotes", json=fresh(R), headers=h["reservations1"]).json()
    assert amt(b["price"]["non_refundable"]) == amt(q["payment_options"]["ADVANCE"]["pay_now"])


# ---------------------------------------------------------------- 3. every guest named at check-in

def test_check_in_needs_the_name_of_every_guest(client, h, R):
    stay = {**fresh(R, 2), "adults": 1, "child_ages": [6]}
    ref = booked(client, R, "FULL", stay)
    arrive(ref)
    rows = staff_view(client, h, ref, "frontdesk1")["guest_rows"]
    adult = next(g for g in rows if g["type"] == "ADULT")
    child = next(g for g in rows if g["type"] != "ADULT")
    body = {"guests": [{"guest_id": adult["id"], "name": "Asha", "id_type": "AADHAAR", "id_number": "1111-2222-3333"}]}
    r = client.post(f"/api/staff/bookings/{ref}/check-in", headers=h["frontdesk1"], json=body)
    assert r.status_code == 422 and "every guest" in r.text
    body["guests"].append({"guest_id": child["id"], "name": "Ravi"})          # a child needs no photo ID
    r = client.post(f"/api/staff/bookings/{ref}/check-in", headers=h["frontdesk1"], json=body)
    assert r.status_code == 200, r.text
    names = {g["name"] for g in staff_view(client, h, ref, "frontdesk1")["guest_rows"]}
    assert names == {"Asha", "Ravi"}


# ---------------------------------------------------------------- 4. booking sources

def test_booking_sources_seeded_and_listed(client, h):
    names = [s["source_name"] for s in client.get("/api/staff/booking-sources", headers=h["reservations1"]).json()]
    for n in ("Phone call", "WhatsApp", "Walk-in", "ECR Villa", "Booking.com", "Airbnb"):
        assert n in names


def test_admin_adds_a_source_and_it_is_used_on_a_booking(client, h, R):
    r = client.post("/api/admin/booking-sources", headers=h["admin1"],
                    json={"source_name": "MakeMyTrip Dec18", "channel": "VOICE", "sends_payment_link": False})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    dup = client.post("/api/admin/booking-sources", headers=h["admin1"], json={"source_name": "makemytrip  dec18"})
    assert dup.status_code == 409
    assert client.post("/api/admin/booking-sources", headers=h["reservations1"],
                       json={"source_name": "Nope"}).status_code == 403
    b = _hold(client, h, R, booking_source_id=sid)
    assert b.status_code == 201, b.text
    assert b.json()["booking_source"] == "MakeMyTrip Dec18"
    assert b.json()["payment_detail"]["links"] == []                         # no payment link for this source
    listed = client.get("/api/staff/bookings", headers=h["reservations1"]).json()
    assert next(x for x in listed if x["reference"] == b.json()["reference"])["source"] == "MakeMyTrip Dec18"
    # retired: no longer listed, and refused on a new booking
    client.put(f"/api/admin/booking-sources/{sid}", headers=h["admin1"],
               json={"source_name": "MakeMyTrip Dec18", "channel": "VOICE", "sends_payment_link": False,
                     "is_active": False})
    assert sid not in [s["id"] for s in client.get("/api/staff/booking-sources", headers=h["reservations1"]).json()]
    assert _hold(client, h, R, booking_source_id=sid).status_code == 422


def test_whatsapp_source_sets_the_channel(client, h, R):
    src = next(s for s in client.get("/api/staff/booking-sources", headers=h["reservations1"]).json()
               if s["source_name"] == "WhatsApp")
    b = _hold(client, h, R, booking_source_id=src["id"]).json()
    assert b["channel"] == "WHATSAPP" and b["payment_detail"]["links"]


# ---------------------------------------------------------------- 5. security deposit

def test_deposit_at_booking_then_refund_after_check_out(client, h, R):
    ref = booked(client, R, "FULL")
    r = client.post(f"/api/staff/bookings/{ref}/deposit", headers=h["frontdesk1"],
                    json={"amount": "3000", "method": "UPI"})
    assert r.status_code == 422 and "UPI reference" in r.text
    r = client.post(f"/api/staff/bookings/{ref}/deposit", headers=h["frontdesk1"],
                    json={"amount": "3000", "method": "UPI", "reference": "UTR-DEP-1"})
    assert r.status_code == 201, r.text
    again = client.post(f"/api/staff/bookings/{ref}/deposit", headers=h["frontdesk1"],
                        json={"amount": "3000", "method": "CASH"})
    assert again.status_code == 409
    v = staff_view(client, h, ref, "frontdesk1")
    assert v["deposit"]["collected_stage"] == "BOOKING" and amt(v["deposit"]["amount"]) == D("3000")
    early = client.post(f"/api/staff/bookings/{ref}/deposit/refund", headers=h["frontdesk1"],
                        json={"method": "CASH"})
    assert early.status_code == 409                                          # only at or after check-out
    arrive(ref)
    assert check_in(client, h, ref, deposit=None).status_code == 200
    out = client.post(f"/api/staff/bookings/{ref}/check-out", headers=h["frontdesk1"], json={})
    assert out.status_code == 200, out.text
    assert out.json()["deposit_returned"] is None and out.json()["deposit_held"] is True
    r = client.post(f"/api/staff/bookings/{ref}/deposit/refund", headers=h["frontdesk1"],
                    json={"deduction": "200", "deduction_reason": "Lost key", "method": "UPI"})
    assert r.status_code == 422 and "UPI reference" in r.text
    r = client.post(f"/api/staff/bookings/{ref}/deposit/refund", headers=h["frontdesk1"],
                    json={"deduction": "200", "deduction_reason": "Lost key", "method": "UPI", "reference": "UTR-BACK"})
    assert r.status_code == 200, r.text
    assert amt(r.json()["refunded"]) == D("2800")
    d = staff_view(client, h, ref, "frontdesk1")["deposit"]
    assert d["status"] == "RETURNED" and d["refund_method"] == "UPI" and d["refund_reference"] == "UTR-BACK"
    twice = client.post(f"/api/staff/bookings/{ref}/deposit/refund", headers=h["frontdesk1"], json={"method": "CASH"})
    assert twice.status_code == 409


def test_deposit_taken_with_the_staff_booking(client, h, R):
    r = _hold(client, h, R, deposit={"amount": "1500", "method": "CASH"})
    assert r.status_code == 201, r.text
    d = staff_view(client, h, r.json()["reference"], "frontdesk1")["deposit"]
    assert d["collected_stage"] == "BOOKING" and amt(d["amount"]) == D("1500") and d["method"] == "CASH"


def test_deposit_amount_editable_at_check_in(client, h, R):
    ref = booked(client, R, "FULL")
    arrive(ref)
    r = check_in(client, h, ref, deposit={"method": "CASH", "amount": "5000"})
    assert r.status_code == 200, r.text
    d = staff_view(client, h, ref, "frontdesk1")["deposit"]
    assert amt(d["amount"]) == D("5000") and d["collected_stage"] == "CHECK_IN"
