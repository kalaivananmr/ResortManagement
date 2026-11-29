"""Phase 3 payments (A5.4, A6, A16-5..8, A16-26..28, A16-34/35, B8.3, B8.12, B8.13, B12) with the
decisions of 28 Nov 2026: 30-minute hold / late payment refunded if dates taken (item 12),
balance before check-in or at check-out and PENDING_BILL (item 3), offline UPI/cash (D-26),
invoice at check-out with reprints (D-27), Razorpay (D-40; simulator until keys are set),
refunds need Administrator approval (D-29)."""
import json
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.db import SessionLocal
from app.main import run_expiry_once, run_outbox_once
from app.models import Resort
from app.models_booking import Booking
from app.services import gateway as gw
from app.services import invoices, payments
from app.services.gateway import sign
from tests.booking_helpers import guest_token, new_mobile, room_ids
from tests.conftest import editable
from tests.pay_helpers import (end_stay, expire_hold, fresh, order_id, pay, scalar, sql, staff_view, start,
                               web_hold)

D = Decimal
IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def drain_outbox() -> None:
    """Background jobs are off in tests: send every due message (the dispatcher works in batches of 50)."""
    while run_outbox_once():
        pass


def amt(x) -> Decimal:
    return D(str(x))


def confirmed_booking(client, R, option="ADVANCE", stay=None):
    b, token = web_hold(client, stay or fresh(R))
    s = start(client, b["reference"], token, option)
    res = pay(order_id(s))
    assert res["webhook"]["outcome"] == "confirmed", res
    return b["reference"], token, s


# ---------------------------------------------------------------- confirmation

def test_a16_5_6_advance_payment_confirms_and_sets_balance(client, h, R):
    """A16-5/6, DB-041: ₹1,000 advance -> CONFIRMED, ADVANCE_PAID, paid 1,000, due = total - 1,000, due date set."""
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token, "ADVANCE")
    assert amt(s["amount"]) == D("1000") and s["checkout"]["mode"] == "redirect"
    assert staff_view(client, h, b["reference"])["status"] == "PENDING_PAYMENT"   # nothing confirmed yet
    pay(order_id(s))
    v = staff_view(client, h, b["reference"])
    total = amt(b["price"]["total"])
    pd = v["payment_detail"]
    assert v["status"] == "CONFIRMED" and v["allocation"]["status"] == "CONFIRMED"
    assert pd["state"] == "ADVANCE_PAID" and amt(pd["amount_paid"]) == D("1000")
    assert amt(pd["amount_due"]) == total - D("1000")
    due = datetime.fromisoformat(pd["next_due_at"]).astimezone(IST)
    ci = datetime.fromisoformat(b["check_in"]).date()
    assert due == datetime.combine(ci - timedelta(days=1), datetime.min.time().replace(hour=12), IST)  # 1 day before
    assert [(s_["component"], s_["status"]) for s_ in pd["schedule"]] == [("ADVANCE", "PAID"), ("BALANCE", "PENDING")]
    assert pd["payments"][0]["receipt"].startswith("RCPT/") and pd["payments"][0]["method"] == "UPI"
    snap = scalar("SELECT cancellation_policy_snapshot::text FROM resort_app.bookings WHERE booking_reference = :r",
                  r=b["reference"])
    assert "Standard cancellation policy" in snap                                   # A7.4 policy snapshot
    events = scalar("SELECT string_agg(event_code || ':' || channel, ',' ORDER BY id) FROM resort_app.notifications "
                    "WHERE booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r)",
                    r=b["reference"])
    assert "BOOKING_CONFIRMED:WHATSAPP" in events and "PAYMENT_RECEIVED:EMAIL" in events


def test_a16_7_full_payment(client, h, R):
    ref, _, s = confirmed_booking(client, R, "FULL")
    pd = staff_view(client, h, ref)["payment_detail"]
    assert pd["state"] == "FULLY_PAID" and amt(pd["amount_due"]) == 0
    assert [(r["component"], r["status"]) for r in pd["schedule"]] == [("FULL", "PAID")]


def test_redirect_alone_does_not_confirm(client, h, R):
    """A5.4: the browser coming back is not proof of payment; only the verified gateway result counts."""
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token)
    pay(order_id(s), deliver_webhook=False)                     # paid at the gateway, webhook lost
    st = client.get(f"/api/booking-status/{b['reference']}").json()
    assert st["status"] == "PENDING_PAYMENT" and st["payment_state"] == "NOT_PAID"


def test_failed_payment_then_retry(client, h, R):
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token)
    pay(order_id(s), fail=True)
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "PENDING_PAYMENT" and v["payment_detail"]["payments"][0]["status"] == "FAILED"
    s2 = start(client, b["reference"], token)
    assert order_id(s2) != order_id(s)
    pay(order_id(s2))
    assert staff_view(client, h, b["reference"])["status"] == "CONFIRMED"


def test_db006_db025_duplicate_webhooks(client, h, R):
    """DB-006: the same payment reported twice -> one outcome. DB-025: a replayed event id is ignored."""
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token)
    res = pay(order_id(s))
    payment = gw.simulator().payments[res["payment_id"]]
    body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": payment}}}).encode()
    sig = sign(body, "dev-only-razorpay-webhook-secret")
    first = client.post("/api/webhooks/payments/razorpay", content=body,
                        headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": "evt_TEST_DUP_1"})
    again = client.post("/api/webhooks/payments/razorpay", content=body,
                        headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": "evt_TEST_DUP_1"})
    assert first.json()["outcome"] == "duplicate"                 # same payment already recorded
    assert again.json()["status"] == "duplicate event ignored"
    pd = staff_view(client, h, b["reference"])
    assert len([x for x in pd["payment_detail"]["payments"] if x["status"] == "SUCCESS"]) == 1
    assert sum(1 for x in pd["history"] if x["new_status"] == "CONFIRMED") == 1


def test_db026_invalid_signature_rejected_and_alerted(client, h, R):
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token)
    body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": "pay_FORGED", "order_id": order_id(s), "amount": 100000, "status": "captured", "method": "upi"}}}}).encode()
    r = client.post("/api/webhooks/payments/razorpay", content=body,
                    headers={"X-Razorpay-Signature": "0" * 64, "X-Razorpay-Event-Id": "evt_FORGED_1"})
    assert r.status_code == 400
    assert staff_view(client, h, b["reference"])["status"] == "PENDING_PAYMENT"
    audit = client.get("/api/admin/audit-logs?entity_name=payment_webhook", headers=h["admin1"]).json()["items"]
    assert audit[0]["action"] == "SIGNATURE_INVALID"


def test_start_payment_after_hold_expired_is_refused(client, R):
    b, token = web_hold(client, fresh(R))
    expire_hold(b["reference"])
    r = client.post(f"/api/bookings/{b['reference']}/payments", json={"option": "ADVANCE"},
                    headers={"X-Guest-Token": token})
    assert r.status_code == 409 and "expired" in r.text


def test_other_customer_cannot_pay_or_see_booking(client, R):
    b, _ = web_hold(client, fresh(R))
    other, _ = guest_token(client)
    r = client.post(f"/api/bookings/{b['reference']}/payments", json={"option": "FULL"},
                    headers={"X-Guest-Token": other})
    assert r.status_code == 404


# ---------------------------------------------------------------- item 12: late payment

def test_db007_late_payment_rooms_free_is_confirmed(client, h, R):
    """Payment after the hold expired, nobody took the rooms -> confirmed, recorded as LATE_SUCCESS."""
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token)
    expire_hold(b["reference"])
    run_expiry_once()
    assert staff_view(client, h, b["reference"])["status"] == "EXPIRED"
    res = pay(order_id(s))
    assert res["webhook"]["outcome"] == "late payment: confirmed"
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "CONFIRMED" and v["history"][-1]["change_reason"].startswith("Payment received after")
    assert scalar("SELECT mismatch_type || ':' || status FROM resort_app.payment_reconciliation_items "
                  "WHERE provider_reference = :p", p=res["payment_id"]) == "LATE_SUCCESS:RESOLVED"


def test_item12_late_payment_dates_taken_is_refunded_automatically(client, h, R):
    """Item 12 (decided): dates taken by someone else -> the money is refunded automatically."""
    stay = fresh(R)
    a, token_a = web_hold(client, stay)
    s = start(client, a["reference"], token_a, "FULL")
    expire_hold(a["reference"])
    run_expiry_once()
    b, token_b = web_hold(client, stay)                          # second guest takes the same room
    res = pay(order_id(s))
    assert res["webhook"]["outcome"] == "late payment: dates taken, refunded automatically"
    v = staff_view(client, h, a["reference"])
    pd = v["payment_detail"]
    assert v["status"] == "EXPIRED" and pd["state"] == "REFUNDED"
    assert pd["refunds"][0]["type"] == "LATE_PAYMENT" and pd["refunds"][0]["status"] == "SUCCESS"
    assert amt(pd["refunds"][0]["amount"]) == amt(a["price"]["total"])
    assert pd["payments"][0]["status"] == "REFUNDED"
    assert staff_view(client, h, b["reference"])["allocation"]["status"] == "HELD"   # B keeps the dates
    assert scalar("SELECT count(*) FROM resort_app.notifications WHERE event_code = 'LATE_PAYMENT_REFUND' AND "
                  "booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=a["reference"]) >= 1


# ---------------------------------------------------------------- payment links (A6.5, B8.12)

def staff_booking(client, h, R, **kw):
    body = {**fresh(R), "full_name": "Link Guest", "mobile": new_mobile(),
            "email": "link.guest@example.com", "channel": "VOICE", "terms_read_to_guest": True, **kw}
    r = client.post("/api/staff/bookings", json=body, headers=h["reservations1"])
    assert r.status_code == 201, r.text
    return r.json()


def test_db039_link_by_whatsapp_and_email(client, h, R):
    """DB-039: hold expiry = link expiry; one link row; two notifications."""
    b = staff_booking(client, h, R, send_whatsapp=True, send_email=True, whatsapp_opt_in=True)   # A12.3 opt-in
    links = b["payment_detail"]["links"]
    assert len(links) == 1 and links[0]["whatsapp"] and links[0]["email"]
    assert links[0]["expires_at"] == b["allocation"]["hold_expires_at"]
    exp = datetime.fromisoformat(links[0]["expires_at"])
    assert timedelta(minutes=59) < exp - datetime.now(timezone.utc) <= timedelta(minutes=60)   # validity 60 min
    rows = sql("SELECT channel FROM resort_app.notifications WHERE event_code = 'PAYMENT_LINK' AND booking_id = "
               "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r) ORDER BY channel",
               r=b["reference"]).scalars().all()
    assert rows == ["EMAIL", "WHATSAPP"]
    drain_outbox()
    sent = scalar("SELECT count(*) FROM resort_app.notifications WHERE event_code = 'PAYMENT_LINK' AND status = 'SENT' "
                  "AND provider_message_id IS NOT NULL AND booking_id = (SELECT id FROM resort_app.bookings "
                  "WHERE booking_reference = :r)", r=b["reference"])
    assert sent == 2
    open_links = client.get("/api/staff/payment-links", headers=h["frontdesk1"]).json()
    assert any(x["booking_reference"] == b["reference"] for x in open_links)


def test_link_paid_confirms_booking(client, h, R):
    b = staff_booking(client, h, R, payment_option="FULL")
    link_id = b["payment_detail"]["links"][0]["url"].rsplit("/", 1)[1]
    res = pay(link_id)
    assert res["webhook"]["outcome"] == "confirmed"
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "CONFIRMED" and v["payment_detail"]["state"] == "FULLY_PAID"
    assert v["payment_detail"]["links"][0]["status"] == "PAID"


def test_db040_link_expires_unpaid(client, h, R):
    """DB-040: hold and link expire; link cancelled at the gateway; dates free; paying is refused."""
    b = staff_booking(client, h, R)
    link_id = b["payment_detail"]["links"][0]["url"].rsplit("/", 1)[1]
    sql("UPDATE resort_app.payment_links SET created_at = now() - interval '61 minutes', "
        "expires_at = now() - interval '1 s' WHERE booking_id = "
        "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=b["reference"])
    expire_hold(b["reference"])
    run_expiry_once()
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "EXPIRED" and v["payment_detail"]["links"][0]["status"] == "EXPIRED"
    assert gw.simulator().links[link_id]["status"] == "cancelled"
    with pytest.raises(gw.GatewayError):
        pay(link_id)


def test_staff_cancels_link_and_dates_are_released(client, h, R):
    b = staff_booking(client, h, R)
    link = client.get("/api/staff/payment-links", headers=h["reservations1"]).json()
    lid = next(x["id"] for x in link if x["booking_reference"] == b["reference"])
    r = client.post(f"/api/staff/payment-links/{lid}/cancel", headers=h["reservations1"])
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "EXPIRED" and v["allocation"]["status"] == "RELEASED"


def test_db042_balance_paid_by_link(client, h, R):
    ref, *_ = confirmed_booking(client, R)
    r = client.post(f"/api/staff/bookings/{ref}/payment-link", json={"send_whatsapp": True}, headers=h["frontdesk1"])
    assert r.status_code == 201, r.text
    pay(r.json()["url"].rsplit("/", 1)[1])
    pd = staff_view(client, h, ref)["payment_detail"]
    assert pd["state"] == "FULLY_PAID" and amt(pd["amount_due"]) == 0
    assert all(s["status"] == "PAID" for s in pd["schedule"])


# ---------------------------------------------------------------- item 3: balance deadline / pending bill

def test_db043_unpaid_balance_after_deadline_is_pending_bill(client, h, R):
    ref, *_ = confirmed_booking(client, R)
    sql("UPDATE resort_app.booking_payment_schedule SET due_at = now() - interval '1 minute' WHERE "
        "payment_component = 'BALANCE' AND booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r)",
        r=ref)
    sql("UPDATE resort_app.bookings SET next_due_at = now() - interval '1 minute' WHERE booking_reference = :r", r=ref)
    with SessionLocal() as db:
        payments.pending_bill_sweep(db)
        db.commit()
    pd = staff_view(client, h, ref)["payment_detail"]
    assert pd["state"] == "PENDING_BILL"
    assert pd["history"][-1]["source"] == "SCHEDULER"


def test_balance_due_at_check_out_setting(client, h, R, current_config):
    """Item 3 (decided): the balance can be due at check-out instead of before check-in."""
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, balance_deadline_type="AT_CHECK_OUT", balance_deadline_value=None))
    stay = fresh(R)
    ref, *_ = confirmed_booking(client, R, stay=stay)
    pd = staff_view(client, h, ref)["payment_detail"]
    due = datetime.fromisoformat(pd["next_due_at"]).astimezone(IST)
    assert due.date().isoformat() == stay["check_out"] and due.hour == 11        # check-out time 11:00


# ---------------------------------------------------------------- D-26: offline balance

def test_d26_offline_balance_upi_four_eyes(client, h, R):
    ref, *_ = confirmed_booking(client, R)
    due = amt(staff_view(client, h, ref)["payment_detail"]["amount_due"])
    no_ref = client.post(f"/api/staff/bookings/{ref}/offline-payments", headers=h["frontdesk1"],
                         json={"amount": str(due), "method": "UPI"})
    assert no_ref.status_code == 422
    r = client.post(f"/api/staff/bookings/{ref}/offline-payments", headers=h["frontdesk1"],
                    json={"amount": str(due), "method": "UPI", "reference": "UPI-REF-123456"})
    assert r.status_code == 201 and r.json()["status"] == "PENDING"
    assert staff_view(client, h, ref)["payment_detail"]["state"] == "ADVANCE_PAID"      # not counted yet
    same = client.post(f"/api/staff/offline-payments/{r.json()['id']}/verify", json={"approve": True},
                       headers=h["frontdesk1"])
    assert same.status_code == 409 and "second person" in same.text                     # DB-029
    ok = client.post(f"/api/staff/offline-payments/{r.json()['id']}/verify", json={"approve": True},
                     headers=h["accounts1"])
    assert ok.status_code == 200 and ok.json()["status"] == "SUCCESS"
    assert staff_view(client, h, ref)["payment_detail"]["state"] == "FULLY_PAID"


def test_d26_offline_methods_follow_setting(client, h, R, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, offline_balance_methods="UPI"))
    ref, *_ = confirmed_booking(client, R)
    r = client.post(f"/api/staff/bookings/{ref}/offline-payments", headers=h["frontdesk1"],
                    json={"amount": "100", "method": "CASH"})
    assert r.status_code == 422 and "CASH is not accepted" in r.text
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, offline_balance_methods=None))
    r = client.post(f"/api/staff/bookings/{ref}/offline-payments", headers=h["frontdesk1"],
                    json={"amount": "100", "method": "UPI", "reference": "x1"})
    assert r.status_code == 409 and "not accepted" in r.text


def test_db029_offline_four_eyes_also_in_database(runtime_tx):
    from sqlalchemy.exc import IntegrityError
    bid = runtime_tx.execute(text("SELECT id FROM bookings LIMIT 1")).scalar()
    uid = runtime_tx.execute(text(  # own test user, so the test does not depend on others having signed in
        "INSERT INTO users (resort_id, identity_provider_subject, display_name) SELECT id, 'test-subject-' || "
        "gen_random_uuid(), 'Schema Test User' FROM resorts LIMIT 1 RETURNING id")).scalar()
    with pytest.raises(IntegrityError, match="chk_offline_verify"):
        runtime_tx.execute(text(
            "INSERT INTO payments (booking_id, payment_kind, provider, idempotency_key, amount, is_offline, "
            "recorded_by_user_id, verified_by_user_id) VALUES (:b, 'BALANCE', 'offline', 'x-4eyes', 10, true, :u, :u)"),
            {"b": bid, "u": uid})


# ---------------------------------------------------------------- D-27: invoices and credit notes

def test_d27_invoice_only_at_check_out_with_reprints(client, h, R):
    ref, *_ = confirmed_booking(client, R, "FULL")
    early = client.post(f"/api/staff/bookings/{ref}/invoice", headers=h["frontdesk1"])
    assert early.status_code == 409 and "issued at check-out" in early.text
    end_stay(ref)
    inv = client.post(f"/api/staff/bookings/{ref}/invoice", headers=h["frontdesk1"])
    assert inv.status_code == 201, inv.text
    doc = inv.json()
    assert doc["number"].startswith("LR/") and len(doc["number"]) <= 16
    d = doc["details"]
    assert d["seller"]["gstin"] == "33ABCDE1234F1Z5" and d["sac"] == "996311" and d["title"] == "TAX INVOICE"
    assert {t["tax_name"] for t in d["taxes"]} == {"CGST", "SGST"}
    assert amt(doc["total_amount"]) == amt(doc["taxable_amount"]) + amt(doc["tax_amount"]) + amt(d["rounding"])
    again = client.post(f"/api/staff/bookings/{ref}/invoice", headers=h["frontdesk1"])
    assert again.status_code == 409 and "duplicate" in again.text
    p1 = client.post(f"/api/staff/invoices/{doc['id']}/print", headers=h["frontdesk1"]).json()
    p2 = client.post(f"/api/staff/invoices/{doc['id']}/print", headers=h["accounts1"]).json()
    assert p1["copy_label"] == "ORIGINAL FOR RECIPIENT" and p2["copy_label"] == "DUPLICATE" and p2["print_number"] == 2
    assert client.post(f"/api/staff/bookings/{ref}/invoice", headers=h["reservations1"]).status_code == 403


def test_invoice_needs_gst_details(client, h, R):
    ref, *_ = confirmed_booking(client, R, "FULL")
    end_stay(ref)
    master = client.get("/api/admin/resort", headers=h["admin1"]).json()
    body = {k: master[k] for k in ("name", "timezone", "legal_name", "gstin", "billing_address", "state_name",
                                   "invoice_prefix")}
    assert client.put("/api/admin/resort", headers=h["admin1"], json={**body, "gstin": "33ABCDE1234F1Z"}).status_code == 422
    client.put("/api/admin/resort", headers=h["admin1"], json={**body, "gstin": None})
    try:
        r = client.post(f"/api/staff/bookings/{ref}/invoice", headers=h["frontdesk1"])
        assert r.status_code == 409 and "GST details are not set" in r.text
    finally:
        client.put("/api/admin/resort", headers=h["admin1"], json=body)


def test_db027_concurrent_invoices_sequential_no_gaps(client, h, R):
    refs = [confirmed_booking(client, R, "FULL")[0] for _ in range(4)]
    for ref in refs:
        end_stay(ref)
    barrier, numbers, errors = threading.Barrier(4), [], []

    def issue(ref):
        db = SessionLocal()
        try:
            resort = db.query(Resort).first()
            b = db.query(Booking).filter_by(booking_reference=ref).one()
            barrier.wait()
            inv = invoices.issue_invoice(db, resort, b, None)
            db.commit()
            numbers.append(inv.document_number)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            db.close()

    ts = [threading.Thread(target=issue, args=(r,)) for r in refs]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    seq = sorted(int(n.rsplit("/", 1)[1]) for n in numbers)
    assert seq == list(range(seq[0], seq[0] + 4))


def test_db028_d29_refund_needs_admin_approval_and_credit_note(client, h, R):
    ref, *_ = confirmed_booking(client, R, "FULL")
    end_stay(ref)
    inv = client.post(f"/api/staff/bookings/{ref}/invoice", headers=h["frontdesk1"]).json()
    pid = staff_view(client, h, ref)["payment_detail"]["payments"][0]["id"]
    r = client.post(f"/api/staff/bookings/{ref}/refunds", headers=h["accounts1"],
                    json={"payment_id": pid, "amount": "500", "reason": "Goodwill: pool closed one day"})
    assert r.status_code == 201 and r.json()["status"] == "PENDING"
    assert client.post(f"/api/admin/refunds/{r.json()['id']}/decide", headers=h["accounts1"],
                       json={"approve": True}).status_code == 403                   # employees cannot approve
    ok = client.post(f"/api/admin/refunds/{r.json()['id']}/decide", headers=h["admin1"], json={"approve": True})
    assert ok.status_code == 200 and ok.json()["status"] == "SUCCESS"
    docs = staff_view(client, h, ref)["documents"]
    cn = next(d for d in docs if d["type"] == "CREDIT_NOTE")
    assert cn["original_invoice_id"] == inv["id"] and amt(cn["total_amount"]) == D("500")
    assert cn["number"].startswith("LRC/") and cn["details"]["original_invoice"] == inv["number"]
    pd = staff_view(client, h, ref)["payment_detail"]
    assert pd["payments"][0]["status"] == "PARTIALLY_REFUNDED" and amt(pd["amount_refunded"]) == D("500")


def test_d29_requester_cannot_approve_own_refund(client, h, R):
    ref, *_ = confirmed_booking(client, R, "FULL")
    pid = staff_view(client, h, ref)["payment_detail"]["payments"][0]["id"]
    r = client.post(f"/api/staff/bookings/{ref}/refunds", headers=h["admin1"],
                    json={"payment_id": pid, "amount": "100", "reason": "Self-approval test"}).json()
    own = client.post(f"/api/admin/refunds/{r['id']}/decide", headers=h["admin1"], json={"approve": True})
    assert own.status_code == 409 and "cannot approve" in own.text


# ---------------------------------------------------------------- reconciliation (A16-28, A16-35)

def test_db046_db047_reconciliation_records_missed_payment_once(client, h, R):
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token)
    res = pay(order_id(s), deliver_webhook=False)
    today = datetime.now(IST).date().isoformat()
    run1 = client.post("/api/finance/reconciliation/run", json={"settlement_date": today}, headers=h["accounts1"])
    assert run1.status_code == 200, run1.text
    assert any(f.get("provider_payment_id") == res["payment_id"] for f in run1.json()["fixed"])
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "CONFIRMED" and v["payment_detail"]["history"][-1]["source"] == "RECONCILIATION"
    run2 = client.post("/api/finance/reconciliation/run", json={"settlement_date": today}, headers=h["accounts1"])
    assert not any(f.get("provider_payment_id") == res["payment_id"] for f in run2.json()["fixed"])
    assert run2.json()["open_items"] == run1.json()["open_items"]


def test_db035_mismatches_listed_for_accounts(client, h, R):
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token)
    res = pay(order_id(s), amount_override=D("999.00"))            # gateway took a different amount
    assert res["webhook"]["outcome"].startswith("amount mismatch")
    assert staff_view(client, h, b["reference"])["payment_detail"]["state"] == "NEEDS_REVIEW"
    stray = gw.simulator().create_order(D("750"), "unknown", {"booking_ref": "NONE"}, None)["id"]
    stray_pay = pay(stray, deliver_webhook=False)
    today = datetime.now(IST).date().isoformat()
    client.post("/api/finance/reconciliation/run", json={"settlement_date": today}, headers=h["accounts1"])
    items = client.get(f"/api/finance/reconciliation?day={today}", headers=h["accounts1"]).json()["items"]
    kinds = {(i["type"], i["provider_reference"]) for i in items}
    assert ("AMOUNT_MISMATCH", res["payment_id"]) in kinds and ("MISSING_IN_SYSTEM", stray_pay["payment_id"]) in kinds
    item = next(i for i in items if i["provider_reference"] == stray_pay["payment_id"])
    ok = client.post(f"/api/finance/reconciliation/items/{item['id']}/resolve", headers=h["accounts1"],
                     json={"notes": "Test payment, refunded at gateway"})
    assert ok.status_code == 200 and ok.json()["status"] == "RESOLVED"


def test_finance_is_accounts_and_admin_only(client, h):
    for who in ("reservations1", "frontdesk1", "guest1"):
        assert client.get("/api/finance/reconciliation", headers=h[who]).status_code == 403
    assert client.get("/api/finance/reconciliation", headers=h["admin1"]).status_code == 200


def test_dispute_recorded_and_staff_notified(client, h, R):
    ref, _, s = confirmed_booking(client, R, "FULL")
    pid = staff_view(client, h, ref)["payment_detail"]["payments"][0]["reference"]
    out = gw.simulator().raise_dispute(pid)
    assert out["outcome"] == "dispute recorded; staff notified"
    assert staff_view(client, h, ref)["payment_detail"]["payments"][0]["status"] == "DISPUTED"
    assert scalar("SELECT count(*) FROM resort_app.payment_disputes d JOIN resort_app.payments p ON p.id = d.payment_id "
                  "WHERE p.provider_payment_id = :p", p=pid) == 1


# ---------------------------------------------------------------- outbox (B8.7, DB-024)

def test_db024_outbox_sends_exactly_once(client, R):
    ref, *_ = confirmed_booking(client, R)
    bid = scalar("SELECT id FROM resort_app.bookings WHERE booking_reference = :r", r=ref)
    assert scalar("SELECT count(*) FROM resort_app.notifications WHERE booking_id = :b AND status = 'PENDING'", b=bid) > 0
    drain_outbox()             # the 'worker restarted' and sends everything due
    assert run_outbox_once() == 0   # running again sends nothing twice
    rows = sql("SELECT status, attempts FROM resort_app.notifications WHERE booking_id = :b", b=bid).all()
    sendable = [r for r in rows if r[0] != "SKIPPED_NO_CONSENT"]     # WhatsApp without opt-in is never sent (DB-036)
    assert sendable and all(r == ("SENT", 1) for r in sendable)
    assert all(r == ("SKIPPED_NO_CONSENT", 0) for r in rows if r not in sendable)


def test_receipt_for_guest(client, R):
    ref, token, _ = confirmed_booking(client, R)
    detail = client.get(f"/api/bookings/{ref}/payment", headers={"X-Guest-Token": token}).json()
    pid = detail["payment_detail"]["payments"][0]["id"]
    rc = client.get(f"/api/bookings/{ref}/receipts/{pid}", headers={"X-Guest-Token": token}).json()
    assert rc["receipt_number"] == f"RCPT/{pid:06d}" and amt(rc["payment"]["amount"]) == D("1000")
    assert "not a tax invoice" in rc["note"]
