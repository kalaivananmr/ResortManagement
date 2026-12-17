"""Phase 5 operations (A5.6, A5.9, A11, A21, B8.9, B12 DB-014/032/066) with the decisions of 28-29 Nov 2026:
ID copy stored with admin-set retention (D-20); no-show marked by staff, no refund (D-21); early check-in /
late check-out by availability with admin-set charges (D-22); security deposit admin-set (D-23); GST on service
charges configurable; invoice at check-out (D-27); balance before check-in or pending bill (item 3).

Seed: early/late charge ₹1,000 each; deposit ₹2,000; ID copies kept 30 days; balance due 1 day before check-in."""
import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.db import SessionLocal
from app.models import Resort
from app.models_booking import Booking
from app.services import cancellation, operations
from tests.booking_helpers import new_mobile, room_ids
from tests.conftest import editable
from tests.pay_helpers import fresh, order_id, pay, scalar, sql, staff_view, start, web_hold

D = Decimal
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00"
       b"\x00\x0cIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x35\x81\x84\x00\x00\x00\x00IEND\xaeB`\x82")


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def amt(x) -> Decimal:
    return D(str(x))


def booked(client, R, option="FULL", stay=None):
    b, token = web_hold(client, stay or fresh(R, 2))      # 2 nights: still in progress when moved to start yesterday
    pay(order_id(start(client, b["reference"], token, option)))
    return b["reference"]


def arrive(ref: str, ci_offset: int = -1) -> None:
    """Test time travel: the stay starts `ci_offset` days from today (default: started yesterday). Price lines,
    payment due dates and the booking's next due date move by the same amount."""
    shift = scalar("SELECT ((now() AT TIME ZONE 'Asia/Kolkata')::date + CAST(:o AS int)) - check_in FROM resort_app.bookings WHERE booking_reference = :r",
                   o=ci_offset, r=ref)
    bid = scalar("SELECT id FROM resort_app.bookings WHERE booking_reference = :r", r=ref)
    sql("UPDATE resort_app.booking_price_lines SET service_date = service_date + :s WHERE booking_id = :b", s=shift, b=bid)
    sql("UPDATE resort_app.booking_payment_schedule SET due_at = due_at + make_interval(days => :s) "
        "WHERE booking_id = :b AND payment_component <> 'ADVANCE' AND payment_component <> 'FULL'", s=shift, b=bid)
    sql("UPDATE resort_app.bookings SET check_in = check_in + :s, check_out = check_out + :s, "
        "next_due_at = next_due_at + make_interval(days => :s) WHERE id = :b", s=shift, b=bid)


def guests_payload(client, h, ref):
    rows = staff_view(client, h, ref, "frontdesk1")["guest_rows"]
    return [{"guest_id": g["id"], "name": f"Guest {i}", "id_type": "AADHAAR", "id_number": f"1234-5678-90{i:02d}"}
            if g["type"] == "ADULT" else {"guest_id": g["id"], "name": f"Child {i}"}   # 18 Dec 2026: every guest named
            for i, g in enumerate(rows)]


def check_in(client, h, ref, who="frontdesk1", **extra):
    body = {"guests": guests_payload(client, h, ref), "deposit": {"method": "CASH"}, **extra}
    return client.post(f"/api/staff/bookings/{ref}/check-in", headers=h[who], json=body)


# ---------------------------------------------------------------- check-in (A5.9)

def test_db066_check_in_needs_photo_id_for_every_adult(client, h, R):
    ref = booked(client, R)
    arrive(ref)
    r = client.post(f"/api/staff/bookings/{ref}/check-in", headers=h["frontdesk1"],
                    json={"guests": [], "deposit": {"method": "CASH"}})
    assert r.status_code == 422 and "photo ID" in r.text
    ok = check_in(client, h, ref)
    assert ok.status_code == 200, ok.text
    v = staff_view(client, h, ref, "frontdesk1")
    assert v["status"] == "CHECKED_IN" and v["checked_in_at"]
    assert all(g["id_type"] == "AADHAAR" and g["id_verified_at"] for g in v["guest_rows"] if g["type"] == "ADULT")
    assert v["deposit"]["status"] == "HELD" and amt(v["deposit"]["amount"]) == D("2000")


def test_d23_deposit_by_upi_needs_its_reference(client, h, R):
    """CR-9 (8 Dec 2026): the deposit is optional (see test_cr_dec08); when taken by UPI the reference is required."""
    ref = booked(client, R)
    arrive(ref)
    r = client.post(f"/api/staff/bookings/{ref}/check-in", headers=h["frontdesk1"],
                    json={"guests": guests_payload(client, h, ref), "deposit": {"method": "UPI"}})
    assert r.status_code == 422 and "UPI reference" in r.text


def test_check_in_not_before_arrival_date(client, h, R):
    ref = booked(client, R)
    r = check_in(client, h, ref)
    assert r.status_code == 409 and "Check-in is from" in r.text


def test_item3_unpaid_balance_blocks_check_in_unless_manager_exception(client, h, R):
    ref = booked(client, R, "ADVANCE")
    arrive(ref)                                  # balance was due the day before check-in
    blocked = check_in(client, h, ref)
    assert blocked.status_code == 409 and "due before check-in" in blocked.text
    fd = check_in(client, h, ref, balance_exception_reason="Guest will pay by UPI tonight")
    assert fd.status_code == 403                 # front desk cannot override
    ok = check_in(client, h, ref, who="admin1", balance_exception_reason="Guest will pay by UPI tonight")
    assert ok.status_code == 200, ok.text
    audit = client.get("/api/admin/audit-logs?entity_name=bookings", headers=h["admin1"]).json()["items"]
    assert any(a["action"] == "CHECKIN_BALANCE_EXCEPTION" and a["entity_id"] == ref for a in audit)


def test_item3_balance_at_check_out_does_not_block(client, h, R, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, balance_deadline_type="AT_CHECK_OUT", balance_deadline_value=None))
    ref = booked(client, R, "ADVANCE")
    arrive(ref)
    assert check_in(client, h, ref).status_code == 200


def test_db032_cancelled_booking_cannot_check_in(client, h, R):
    ref = booked(client, R)
    client.post(f"/api/staff/bookings/{ref}/cancel", headers=h["reservations1"], json={"reason": "Changed plans"})
    arrive(ref)
    r = check_in(client, h, ref)
    assert r.status_code == 409 and "CANCELLED booking cannot become CHECKED_IN" in r.text


def test_db014_concurrent_cancellation_and_check_in(client, h, R):
    """DB-014: only one of the two transitions can happen."""
    ref = booked(client, R)
    arrive(ref)
    guests = guests_payload(client, h, ref)
    uid = scalar("SELECT id FROM resort_app.users ORDER BY id LIMIT 1")
    barrier, results = threading.Barrier(2), []

    def act(kind):
        db = SessionLocal()
        try:
            resort = db.query(Resort).first()
            b = db.query(Booking).filter_by(booking_reference=ref).one()
            barrier.wait()
            if kind == "cancel":
                cancellation.cancel(db, resort, b, "CUSTOMER", "Race test", uid)
            else:
                operations.check_in(db, resort, b, guests, {"method": "CASH"}, None, uid, set())
            db.commit()
            results.append((kind, "ok"))
        except HTTPException as e:
            db.rollback()
            results.append((kind, e.status_code))
        finally:
            db.close()

    ts = [threading.Thread(target=act, args=(k,)) for k in ("cancel", "checkin")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(r[1] for r in results if r[1] != "ok") == [409] and sum(r[1] == "ok" for r in results) == 1
    status = scalar("SELECT status::text FROM resort_app.bookings WHERE booking_reference = :r", r=ref)
    assert status in ("CANCELLED", "CHECKED_IN")


# ---------------------------------------------------------------- early check-in / late check-out (D-22)

def test_d22_early_check_in_charge_and_availability(client, h, R):
    ref = booked(client, R)
    r = client.post(f"/api/staff/bookings/{ref}/early-check-in", headers=h["frontdesk1"])
    assert r.status_code == 200, r.text
    assert amt(r.json()["charge"]) == D("1000")
    v = staff_view(client, h, ref, "frontdesk1")
    assert any(ln["line_type"] == "EARLY_CHECKIN" for ln in v["price"]["lines"])
    assert v["payment_detail"]["state"] == "ADDITIONAL_DUE" and amt(v["payment_detail"]["amount_due"]) == D("1000")
    again = client.post(f"/api/staff/bookings/{ref}/early-check-in", headers=h["frontdesk1"])
    assert again.status_code == 409 and "already" in again.text


def test_d22_late_check_out_refused_when_next_night_is_booked(client, h, R):
    from datetime import date
    s1 = fresh(R, 2)
    ref = booked(client, R, stay=s1)
    nxt = date.fromisoformat(s1["check_out"])
    booked(client, R, stay={**s1, "check_in": str(nxt), "check_out": str(nxt + timedelta(days=1))})
    r = client.post(f"/api/staff/bookings/{ref}/late-check-out", headers=h["frontdesk1"])
    assert r.status_code == 409 and "is booked on" in r.text


def test_d22_not_offered_without_a_charge(client, h, R, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, late_checkout_charge=None))
    ref = booked(client, R)
    r = client.post(f"/api/staff/bookings/{ref}/late-check-out", headers=h["frontdesk1"])
    assert r.status_code == 409 and "not offered" in r.text


def test_gst_on_service_charges_is_configurable(client, h, R, current_config):
    """Decided 29 Nov 2026: tax on the date-change fee and other service charges is a setting."""
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, service_charges_taxable=True))
    # 9 Dec 2026: with no SERVICE tax rule the charge is still made, untaxed (no tax rule never blocks).
    untaxed = booked(client, R)
    r = client.post(f"/api/staff/bookings/{untaxed}/late-check-out", headers=h["frontdesk1"])
    assert r.status_code == 200 and amt(r.json()["tax"]) == D("0"), r.text
    ref = booked(client, R)
    t = client.post("/api/admin/tax-rules", headers=h["admin1"], json={
        "tax_name": "GST services", "tax_rate": "18", "applies_to": "SERVICE", "valid_from": "2026-11-01",
        "sac_code": "998552"})
    assert t.status_code == 201, t.text
    try:
        r = client.post(f"/api/staff/bookings/{ref}/late-check-out", headers=h["frontdesk1"])
        assert r.status_code == 200 and amt(r.json()["tax"]) == D("180")
        late = next(ln for ln in staff_view(client, h, ref, "frontdesk1")["price"]["lines"] if ln["line_type"] == "LATE_CHECKOUT")
        assert amt(late["tax_amount"]) == D("180")
    finally:
        client.post(f"/api/admin/tax-rules/{t.json()['id']}/end", headers=h["admin1"], json={"deactivate": True})


# ---------------------------------------------------------------- check-out

def test_check_out_returns_deposit_issues_invoice_and_flags_pending_bill(client, h, R, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, balance_deadline_type="AT_CHECK_OUT", balance_deadline_value=None))
    ref = booked(client, R, "ADVANCE")
    arrive(ref)
    assert check_in(client, h, ref).status_code == 200
    no_reason = client.post(f"/api/staff/bookings/{ref}/check-out", headers=h["frontdesk1"],
                            json={"deposit_deduction": "500", "deposit_refund_method": "CASH"})
    assert no_reason.status_code == 422 and "reason" in no_reason.text
    r = client.post(f"/api/staff/bookings/{ref}/check-out", headers=h["frontdesk1"],
                    json={"deposit_deduction": "500", "deduction_reason": "Broken glass",
                          "deposit_refund_method": "CASH"})     # 18 Dec 2026: refunded now, in cash
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "CHECKED_OUT" and amt(out["deposit_returned"]) == D("1500")
    assert out["invoice"] and out["invoice"].startswith("LR/")                  # D-27: invoiced at check-out
    assert out["payment_state"] == "PENDING_BILL"                               # item 3: unpaid at check-out
    v = staff_view(client, h, ref, "frontdesk1")
    assert v["deposit"]["status"] == "RETURNED" and v["deposit"]["deduction_reason"] == "Broken glass"
    assert v["deposit"]["refund_method"] == "CASH"


# ---------------------------------------------------------------- no-show (D-21)

def test_d21_no_show_marked_by_staff_no_refund(client, h, R):
    early = booked(client, R)
    r = client.post(f"/api/staff/bookings/{early}/no-show", headers=h["frontdesk1"], json={"reason": "Did not arrive"})
    assert r.status_code == 409 and "after its check-in time" in r.text
    ref = booked(client, R)
    arrive(ref)                                          # check-in time was yesterday
    late = client.get("/api/staff/late-arrivals", headers=h["frontdesk1"]).json()
    assert any(x["reference"] == ref for x in late)      # the reminder list
    r = client.post(f"/api/staff/bookings/{ref}/no-show", headers=h["frontdesk1"], json={"reason": "Did not arrive"})
    assert r.status_code == 200 and r.json()["status"] == "NO_SHOW" and r.json()["refund"] == "0.00"
    v = staff_view(client, h, ref, "frontdesk1")
    assert v["allocation"]["status"] == "RELEASED" and not v["payment_detail"]["refunds"]
    assert amt(v["payment_detail"]["amount_due"]) == 0


# ---------------------------------------------------------------- ID copies (D-20)

def test_d20_id_copy_encrypted_viewable_audited_and_purged(client, h, R):
    ref = booked(client, R)
    gid = staff_view(client, h, ref, "frontdesk1")["guest_rows"][0]["id"]
    up = client.post(f"/api/staff/bookings/{ref}/guests/{gid}/id-copy", headers=h["frontdesk1"],
                     files={"file": ("id.png", PNG, "image/png")})
    assert up.status_code == 201, up.text
    doc = up.json()["id"]
    stored = scalar("SELECT encrypted_content FROM resort_app.guest_id_documents WHERE id = :i", i=doc)
    assert PNG not in bytes(stored)                                         # encrypted at rest
    view = client.get(f"/api/staff/id-copies/{doc}", headers=h["frontdesk1"])
    assert view.status_code == 200 and view.content == PNG
    assert client.get(f"/api/staff/id-copies/{doc}", headers=h["reservations1"]).status_code == 403
    audit = client.get("/api/admin/audit-logs?entity_name=guest_id_documents", headers=h["admin1"]).json()["items"]
    assert {"STORE", "VIEW"} <= {a["action"] for a in audit if a["entity_id"] == str(doc)}
    sql("UPDATE resort_app.guest_id_documents SET delete_after = now() - interval '1 s' WHERE id = :i", i=doc)
    with SessionLocal() as db:
        assert operations.purge_id_copies(db) >= 1
        db.commit()
    assert client.get(f"/api/staff/id-copies/{doc}", headers=h["frontdesk1"]).status_code == 410


def test_d20_no_copies_without_retention_setting(client, h, R, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, id_copy_retention_days=None))
    ref = booked(client, R)
    gid = staff_view(client, h, ref, "frontdesk1")["guest_rows"][0]["id"]
    r = client.post(f"/api/staff/bookings/{ref}/guests/{gid}/id-copy", headers=h["frontdesk1"],
                    files={"file": ("id.png", PNG, "image/png")})
    assert r.status_code == 409


# ---------------------------------------------------------------- guest count and contact (A5.6 other changes)

def test_change_guest_count_reprices_extra_guests(client, h, R):
    ref = booked(client, R)                                 # 2 adults, 2 nights, paid in full
    r = client.post(f"/api/staff/bookings/{ref}/guests", headers=h["reservations1"], json={"adults": 4})
    assert r.status_code == 200, r.text
    assert amt(r.json()["difference"]) == D("3150")         # 2 extra adults × ₹750 × 2 nights + 5% GST
    v = staff_view(client, h, ref)
    assert v["guests"]["adults"] == 4 and v["payment_detail"]["state"] == "ADDITIONAL_DUE"
    too_many = client.post(f"/api/staff/bookings/{ref}/guests", headers=h["reservations1"], json={"adults": 5})
    assert too_many.status_code == 422


def test_change_contact_is_audited_without_repricing(client, h, R):
    ref = booked(client, R)
    before = staff_view(client, h, ref)["price"]["total"]
    r = client.post(f"/api/staff/bookings/{ref}/contact", headers=h["reservations1"],
                    json={"full_name": "Corrected Name", "email": "new@example.com"})
    assert r.status_code == 200
    v = staff_view(client, h, ref)
    assert v["customer"]["name"] == "Corrected Name" and v["price"]["total"] == before
    assert v["amendments"][-1]["amendment_type"] == "CONTACT"


# ---------------------------------------------------------------- enquiries (A11)

def test_a11_enquiry_quote_follow_up_and_conversion(client, h, R):
    s = fresh(R)
    body = {"full_name": "Enquiry Guest", "mobile": new_mobile(), "channel": "VOICE", "check_in": s["check_in"],
            "check_out": s["check_out"], "adults": 2, "room_ids": s["room_ids"], "food_requirements": "Vegetarian",
            "remarks": "Wants a quiet room"}
    e = client.post("/api/staff/enquiries", headers=h["reservations1"], json=body)
    assert e.status_code == 201, e.text
    e = e.json()
    engine = client.post("/api/quotes", json={k: s[k] for k in ("check_in", "check_out", "room_ids", "adults")}).json()
    assert e["status"] == "QUOTED" and amt(e["quoted_total"]) == amt(engine["total"])   # same central engine
    assert e["availability_result"].startswith("Available")
    assert e["assigned_to"] == "Ravi Reservations"
    p = client.patch(f"/api/staff/enquiries/{e['id']}", headers=h["reservations1"],
                     json={"status": "FOLLOW_UP", "follow_up_at": "2027-01-02T10:00:00+05:30"}).json()
    assert p["status"] == "FOLLOW_UP" and p["follow_up_at"]
    b = client.post("/api/staff/bookings", headers=h["reservations1"], json={
        **s, "full_name": "Enquiry Guest", "mobile": body["mobile"], "channel": "VOICE", "terms_read_to_guest": True,
        "enquiry_id": e["id"]})
    assert b.status_code == 201, b.text
    after = client.get(f"/api/staff/enquiries/{e['id']}", headers=h["reservations1"]).json()
    assert after["status"] == "CONVERTED" and after["booking_reference"] == b.json()["reference"]


# ---------------------------------------------------------------- reports (A21) and front desk

def test_a21_reports_with_csv_and_role_rules(client, h, R):
    ref = booked(client, R, "ADVANCE")
    arrive(ref, 0)
    today = scalar("SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date")
    q = {"start": str(today - timedelta(days=1)), "end": str(today + timedelta(days=2))}
    ad = client.get("/api/reports/arrivals-departures", headers=h["frontdesk1"], params=q).json()
    assert any(r[2] == ref and r[0] == "Arrival" for r in ad["rows"])
    bal = client.get("/api/reports/balances", headers=h["frontdesk1"], params=q).json()
    assert any(r[0] == ref for r in bal["rows"])
    csv = client.get("/api/reports/balances", headers=h["frontdesk1"], params={**q, "format": "csv"})
    assert csv.headers["content-type"].startswith("text/csv") and csv.text.startswith("Reference,Guest,Mobile")
    assert client.get("/api/reports/gst-summary", headers=h["frontdesk1"], params=q).status_code == 403
    pay_rep = client.get("/api/reports/payments", headers=h["accounts1"], params=q).json()
    assert any(r[3] == ref for r in pay_rep["rows"])
    gst = client.get("/api/reports/gst-summary", headers=h["accounts1"], params=q).json()
    assert "by_rate" in gst["totals"]
    fd = client.get("/api/staff/front-desk", headers=h["frontdesk1"]).json()
    assert any(a["reference"] == ref for a in fd["arrivals"])
