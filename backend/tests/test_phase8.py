"""Phase 8: customer area, reports, privacy and retention, hardening (A19, A20, A21, B11) with the decisions of
28-29 Nov 2026: D-13 bulk and single bookings, whole resort and single room; D-14 agencies are ordinary customers;
D-34 discounts with a maximum percentage per discount set by the administrator; D-37 RPO/RTO 30 minutes;
D-38 personal data kept for an admin-set number of years and months, then anonymised; D-39 walk-in channel.

Seed: WELCOME10 = 10% (max 10%); FLAT500 = Rs 500 off, at least 2 nights (max 15%); "Long stay" automatic 8% for
5+ nights (off); staff manual discount up to 10%; retention 1 year 5 months."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.booking_helpers import guest_token, new_mobile, room_ids
from tests.conftest import editable
from tests.pay_helpers import fresh, order_id, pay, scalar, sql, start, web_hold

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def amt(x) -> Decimal:
    return D(str(x))


def quote(client, stay, **kw):
    return client.post("/api/quotes", json={**stay, **kw})


# ---------------------------------------------------------------- D-34 discounts

def test_d34_promo_code_reduces_stay_charges_before_tax(client, R):
    s = fresh(R, 2)
    full = quote(client, s).json()
    q = quote(client, s, promo_code="welcome10").json()                       # codes are not case-sensitive
    stay = amt(full["subtotal"])
    assert amt(q["discount_total"]) == stay / 10 and q["discount"]["code"] == "WELCOME10"
    assert amt(q["subtotal"]) == stay - stay / 10
    assert amt(q["tax_total"]) == amt(full["tax_total"]) * D("0.9")          # GST on the discounted value
    assert sum(amt(ln["discount_amount"]) for ln in q["lines"]) == amt(q["discount_total"])
    bad = quote(client, s, promo_code="NOSUCH")
    assert bad.status_code == 422 and "Promo code NOSUCH does not exist" in bad.text


def test_d34_fixed_discount_conditions_and_cap(client, R):
    one = quote(client, fresh(R, 1), promo_code="FLAT500")
    assert one.status_code == 422 and "needs a stay of at least 2 nights" in one.text
    q = quote(client, fresh(R, 2), promo_code="FLAT500").json()
    assert amt(q["discount_total"]) == 500 and q["discount"]["percent_of_stay"] <= 15


def test_d34_admin_sets_a_maximum_per_discount(client, h):
    body = {"rule_name": "Too generous", "kind": "PROMO_CODE", "code": "BIG30", "discount_type": "PERCENT",
            "value": "30", "max_percent": "20", "valid_from": "2026-11-01"}
    r = client.post("/api/admin/discounts", headers=h["admin1"], json=body)
    assert r.status_code == 422 and "above its maximum" in r.text
    with pytest.raises(Exception, match="chk_discount_percent_cap"):          # database backstop
        sql("INSERT INTO resort_app.discount_rules (resort_id, code, discount_type, value, valid_from, max_percent) "
            "VALUES (1, 'X30', 'PERCENT', 30, '2026-11-01', 20)")
    assert client.post("/api/admin/discounts", headers=h["reservations1"], json=body).status_code == 403
    ok = client.post("/api/admin/discounts", headers=h["admin1"], json={**body, "value": "20", "code": "BIG20"})
    assert ok.status_code == 201 and ok.json()["code"] == "BIG20"
    assert client.post("/api/admin/discounts", headers=h["admin1"],
                       json={**body, "value": "5", "code": "big20"}).status_code == 409   # code already exists


def test_d34_max_uses_and_snapshot(client, h, R):
    r = client.post("/api/admin/discounts", headers=h["admin1"], json={
        "rule_name": "Once only", "kind": "PROMO_CODE", "code": "ONCE5", "discount_type": "PERCENT", "value": "5",
        "max_percent": "5", "valid_from": "2026-11-01", "max_uses": 1})
    assert r.status_code == 201
    b, token = web_hold(client, {**fresh(R, 1), "promo_code": "ONCE5"})
    assert amt(b["price"]["discount"]) > 0 if "discount" in b["price"] else True
    assert scalar("SELECT discount_code FROM resort_app.bookings WHERE booking_reference = :r", r=b["reference"]) == "ONCE5"
    again = quote(client, fresh(R, 1), promo_code="ONCE5")
    assert again.status_code == 422 and "has been fully used" in again.text


def test_d34_automatic_long_stay_offer(client, h, R):
    rule = next(x for x in client.get("/api/admin/discounts", headers=h["admin1"]).json() if x["kind"] == "AUTOMATIC")
    body = {k: rule[k] for k in ("rule_name", "kind", "code", "discount_type", "value", "max_percent", "min_nights",
                                 "valid_from", "valid_to", "max_uses")}
    client.put(f"/api/admin/discounts/{rule['id']}", headers=h["admin1"], json={**body, "is_active": True})
    try:
        s = fresh(R, 5)
        q = quote(client, s).json()
        assert q["discount"]["source"] == "AUTOMATIC" and amt(q["discount_total"]) == amt(q["stay_value_before_discount"]) * D("0.08")
        assert quote(client, fresh(R, 3)).json()["discount"] is None                 # under 5 nights
        both = quote(client, s, promo_code="WELCOME10").json()                       # the larger one wins
        assert both["discount"]["code"] == "WELCOME10"
    finally:
        client.put(f"/api/admin/discounts/{rule['id']}", headers=h["admin1"], json={**body, "is_active": False})


def test_d34_staff_manual_discount_capped_and_explained(client, h, R):
    s = fresh(R, 1)
    ok = client.post("/api/staff/quotes", headers=h["reservations1"],
                     json={**s, "manual_discount_percent": "10", "manual_discount_reason": "Returning guest"})
    assert ok.status_code == 200 and ok.json()["discount"]["source"] == "MANUAL"
    over = client.post("/api/staff/quotes", headers=h["reservations1"],
                       json={**s, "manual_discount_percent": "12", "manual_discount_reason": "x"})
    assert over.status_code == 422 and "at most 10%" in over.text
    no_reason = client.post("/api/staff/quotes", headers=h["reservations1"], json={**s, "manual_discount_percent": "5"})
    assert no_reason.status_code == 422 and "reason" in no_reason.text
    assert quote(client, s, manual_discount_percent="5").status_code == 422      # guests cannot give themselves one
    b = client.post("/api/staff/bookings", headers=h["reservations1"], json={
        **fresh(R, 1), "full_name": "Manual Guest", "mobile": new_mobile(), "channel": "VOICE", "terms_read_to_guest": True,
        "manual_discount_percent": "10", "manual_discount_reason": "Returning guest"})
    assert b.status_code == 201, b.text
    row = sql("SELECT manual_discount_percent, manual_discount_reason, discount_by_user_id, discount_amount FROM "
              "resort_app.bookings WHERE booking_reference = :r", r=b.json()["reference"]).first()
    assert row[0] == 10 and row[1] == "Returning guest" and row[2] and row[3] > 0


def test_d34_discount_kept_on_date_change_and_used_for_refunds(client, h, R):
    s = fresh(R, 2)
    b, token = web_hold(client, {**s, "promo_code": "WELCOME10"})
    ref = b["reference"]
    pay(order_id(start(client, ref, token, "FULL")))
    new = fresh(R, 2)
    while new["room_ids"] != s["room_ids"]:
        new = fresh(R, 2)
    r = client.post(f"/api/admin/bookings/{ref}/date-change", headers=h["admin1"],
                    json={"check_in": new["check_in"], "check_out": new["check_out"], "policy_accepted": True})
    assert r.status_code == 200, r.text
    disc = scalar("SELECT discount_amount FROM resort_app.bookings WHERE booking_reference = :r", r=ref)
    stay = sum(amt(ln["line_total"]) + amt(ln["discount_amount"]) for ln in
               client.get(f"/api/staff/bookings/{ref}", headers=h["admin1"]).json()["price"]["lines"]
               if ln["line_type"] == "ROOM_NIGHT")
    assert disc == stay / 10                                                   # 10% of the new stay
    p = client.get(f"/api/staff/bookings/{ref}/cancellation-preview", headers=h["reservations1"]).json()
    assert amt(p["stay_charges_before_tax"]) == stay - disc                    # refunds use what was charged


def test_invoice_shows_the_discount(client, h, R):
    from tests.pay_helpers import end_stay
    b, token = web_hold(client, {**fresh(R, 1), "promo_code": "WELCOME10"})
    pay(order_id(start(client, b["reference"], token, "FULL")))
    end_stay(b["reference"])
    inv = client.post(f"/api/staff/bookings/{b['reference']}/invoice", headers=h["frontdesk1"]).json()
    room = next(ln for ln in inv["details"]["lines"] if "Room" in ln["description"])
    assert amt(room["discount"]) > 0 and amt(inv["details"]["discount_total"]) == amt(room["discount"])
    assert amt(room["amount"]) == amt(room["rate"]) - amt(room["discount"])


# ---------------------------------------------------------------- D-39 walk-in, D-13, D-14

def test_d39_walk_in_paid_at_the_desk_and_verified_by_a_second_person(client, h, R):
    b = client.post("/api/staff/bookings", headers=h["frontdesk1"], json={
        **fresh(R, 1), "full_name": "Walk In Guest", "mobile": new_mobile(), "channel": "WALK_IN", "terms_read_to_guest": True})
    assert b.status_code == 201, b.text
    ref = b.json()["reference"]
    assert not b.json()["payment_detail"]["links"]                              # no payment link for a walk-in
    total = amt(b.json()["price"]["total"])
    wrong = client.post(f"/api/staff/bookings/{ref}/offline-payments", headers=h["frontdesk1"],
                        json={"amount": "123", "method": "CASH"})
    assert wrong.status_code == 422 and "advance" in wrong.text
    p = client.post(f"/api/staff/bookings/{ref}/offline-payments", headers=h["frontdesk1"],
                    json={"amount": str(total), "method": "CASH"}).json()
    assert client.post(f"/api/staff/offline-payments/{p['id']}/verify", headers=h["frontdesk1"],
                       json={"approve": True}).status_code == 409                 # four-eyes rule (DB-029)
    v = client.post(f"/api/staff/offline-payments/{p['id']}/verify", headers=h["reservations1"], json={"approve": True})
    assert v.status_code == 200, v.text
    row = sql("SELECT status::text, payment_state::text, booking_channel::text FROM resort_app.bookings "
              "WHERE booking_reference = :r", r=ref).first()
    assert tuple(row) == ("CONFIRMED", "FULLY_PAID", "WALK_IN")


@pytest.mark.parametrize("kind", ["single room", "bulk (two rooms)", "whole resort"])
def test_d13_d14_single_bulk_and_whole_resort_bookings_for_any_customer(client, R, kind):
    s = fresh(R, 1)
    # dates no other test uses (the shared slots of fresh() rotate rooms on the same days)
    far = date.today() + timedelta(days=720 + {"single room": 0, "bulk (two rooms)": 3, "whole resort": 6}[kind])
    stay = {**s, "check_in": str(far), "check_out": str(far + timedelta(days=1))}
    if kind == "bulk (two rooms)":
        stay["room_ids"], stay["adults"] = [R["R1"], R["R2"]], 6
    if kind == "whole resort":
        stay["room_ids"], stay["whole_resort"], stay["adults"] = [], True, 10
    token, _ = guest_token(client)
    r = client.post("/api/holds", json={**stay, "full_name": "Sunrise Travels (agency booking)", "accept_terms": True},
                    headers={"X-Guest-Token": token})
    assert r.status_code == 201, r.text                                         # D-14: no agency channel or rates
    pay(order_id(start(client, r.json()["reference"], token, "FULL")))
    assert scalar("SELECT status::text FROM resort_app.bookings WHERE booking_reference = :r",
                  r=r.json()["reference"]) == "CONFIRMED"


# ---------------------------------------------------------------- A20 privacy, D-38 retention

def test_d38_retention_setting_years_and_months(client, h, current_config):
    put = lambda **c: client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],  # noqa: E731
                                 json=editable(current_config, **c))
    assert current_config["personal_data_retention_years"] == 1 and current_config["personal_data_retention_months"] == 5
    assert put(personal_data_retention_years=2, personal_data_retention_months=None).status_code == 422
    assert put(personal_data_retention_years=0, personal_data_retention_months=0).status_code == 422
    assert put(personal_data_retention_years=0, personal_data_retention_months=12).status_code == 422
    assert put(personal_data_retention_years=0, personal_data_retention_months=7).status_code == 200
    st = client.get("/api/admin/privacy/retention", headers=h["admin1"]).json()
    assert st["months"] == 7 and st["cutoff"]


def _paid_guest(client, R):
    b, token = web_hold(client, fresh(R, 1))
    pay(order_id(start(client, b["reference"], token, "FULL")))
    return b["reference"], token


def _age(ref, days):
    """Move a finished stay into the past (test helper), as if it ended `days` ago."""
    sql("UPDATE resort_app.booking_price_lines SET service_date = (now() AT TIME ZONE 'Asia/Kolkata')::date - :d - 1 WHERE booking_id = "
        "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", d=days, r=ref)
    sql("UPDATE resort_app.bookings SET check_in = (now() AT TIME ZONE 'Asia/Kolkata')::date - :d - 1, check_out = (now() AT TIME ZONE 'Asia/Kolkata')::date - :d, "
        "status = 'CHECKED_OUT', updated_at = now() - make_interval(days => :d) WHERE booking_reference = :r", d=days, r=ref)
    sql("UPDATE resort_app.customers SET created_at = now() - make_interval(days => :d + 10) WHERE id = "
        "(SELECT customer_id FROM resort_app.bookings WHERE booking_reference = :r)", d=days, r=ref)


def test_d38_retention_anonymises_old_customers_and_keeps_financial_records(client, h, R):
    old_ref, token = _paid_guest(client, R)
    recent_ref, _ = _paid_guest(client, R)
    _age(old_ref, 600)          # longer ago than 1 year 5 months
    _age(recent_ref, 300)       # within it
    total = scalar("SELECT total_amount FROM resort_app.bookings WHERE booking_reference = :r", r=old_ref)
    r = client.post("/api/admin/privacy/retention/run", headers=h["admin1"]).json()
    assert r["ran"] and r["anonymised"] >= 1
    old = sql("SELECT c.full_name, c.mobile_e164, c.email, c.anonymised_at, b.total_amount, b.booking_reference "
              "FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id "
              "WHERE b.booking_reference = :r", r=old_ref).first()
    assert old[0] == "Anonymised guest" and old[1].startswith("ANON-") and old[2] is None and old[3]
    assert old[4] == total and old[5] == old_ref                                 # financial record kept
    assert scalar("SELECT c.anonymised_at FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id "
                  "WHERE b.booking_reference = :r", r=recent_ref) is None
    assert client.get("/api/my/bookings", headers={"X-Guest-Token": token}).status_code == 401   # session ends
    assert client.post("/api/admin/privacy/retention/run", headers=h["reservations1"]).status_code == 403


def test_a20_customer_sees_corrects_and_deletes_their_data(client, h, R):
    ref, token = _paid_guest(client, R)
    g = {"X-Guest-Token": token}
    mine = client.get("/api/my/bookings", headers=g).json()
    assert [b["reference"] for b in mine] == [ref]
    data = client.get("/api/my/data", headers=g)
    assert data.status_code == 200 and ref in data.text and "attachment" in data.headers["content-disposition"]
    prof = client.get("/api/my/profile", headers=g).json()
    assert prof["requests"][0]["request_type"] == "ACCESS" and prof["requests"][0]["status"] == "COMPLETED"
    c = client.put("/api/my/consents", headers=g, json={"marketing": True}).json()
    assert c["marketing"] is True and c["whatsapp"] is False
    client.put("/api/my/consents", headers=g, json={"marketing": False})
    assert any(r["request_type"] == "WITHDRAW_CONSENT" for r in client.get("/api/my/profile", headers=g).json()["requests"])
    corr = client.post("/api/my/requests", headers=g, json={"request_type": "CORRECTION", "details": "My name is Pay G. Kumar"})
    assert corr.status_code == 201
    done = client.post(f"/api/admin/privacy/requests/{corr.json()['id']}/decide", headers=h["admin1"],
                       json={"approve": True, "notes": "Name corrected", "full_name": "Pay G. Kumar"}).json()
    assert done["status"] == "COMPLETED" and done["customer"] == "Pay G. Kumar"
    dele = client.post("/api/my/requests", headers=g, json={"request_type": "DELETION"}).json()
    blocked = client.post(f"/api/admin/privacy/requests/{dele['id']}/decide", headers=h["admin1"],
                          json={"approve": True, "notes": "Delete"})
    assert blocked.status_code == 409 and "not finished yet" in blocked.text    # a future stay is still open
    _age(ref, 5)
    ok = client.post(f"/api/admin/privacy/requests/{dele['id']}/decide", headers=h["admin1"],
                     json={"approve": True, "notes": "Deleted after the stay (DB-037)"})
    assert ok.status_code == 200 and ok.json()["customer"] == "Anonymised guest"
    assert scalar("SELECT count(*) FROM resort_app.payments p JOIN resort_app.bookings b ON b.id = p.booking_id "
                  "WHERE b.booking_reference = :r", r=ref) >= 1                  # payments kept (accounting law)
    assert client.get("/api/admin/privacy/requests", headers=h["frontdesk1"]).status_code == 403


# ---------------------------------------------------------------- A21 reports

def test_a21_p2_reports_and_role_rules(client, h, R):
    b, token = web_hold(client, {**fresh(R, 1), "promo_code": "WELCOME10"})
    pay(order_id(start(client, b["reference"], token, "FULL")))
    d = scalar("SELECT check_in FROM resort_app.bookings WHERE booking_reference = :r", r=b["reference"])
    occ = client.get("/api/reports/occupancy-revenue", headers=h["accounts1"],
                     params={"start": str(d), "end": str(d)}).json()
    row = occ["rows"][0]
    assert row[3] == 3 and row[4] >= 1 and row[11] > 0                          # available, sold, discounts
    assert client.get("/api/reports/occupancy-revenue", headers=h["frontdesk1"],
                      params={"start": str(d), "end": str(d)}).status_code == 403
    today = str(date.today())
    conv = client.get("/api/reports/enquiry-conversion", headers=h["reservations1"],
                      params={"start": "2026-01-01", "end": "2030-12-31"}).json()
    assert conv["columns"][0] == "Channel" and "direct_bookings" in conv["totals"]
    disc = client.get("/api/reports/discounts", headers=h["accounts1"], params={"start": today, "end": today}).json()
    assert any(r[1] == b["reference"] and r[4] == "WELCOME10" for r in disc["rows"])
    tiers = client.get("/api/reports/cancellations-by-tier", headers=h["reservations1"],
                       params={"start": "2026-01-01", "end": "2030-12-31"})
    assert tiers.status_code == 200
    csv = client.get("/api/reports/discounts", headers=h["accounts1"], params={"start": today, "end": today, "format": "csv"})
    assert "WELCOME10" in csv.text
    assert client.get("/api/reports/reconciliation", headers=h["accounts1"],
                      params={"start": today, "end": today}).status_code == 200


# ---------------------------------------------------------------- hardening

def test_b11_system_health_and_signature_alert(client, h):
    raw = b'{"event": "payment.captured"}'
    r = client.post("/api/webhooks/payments/razorpay", content=raw, headers={"X-Razorpay-Signature": "forged"})
    assert r.status_code in (400, 401)
    health = client.get("/api/admin/health", headers=h["admin1"]).json()
    by = {c["check"]: c for c in health["checks"]}
    assert by["Webhook signatures rejected (24 h)"]["ok"] is False and by["Webhook signatures rejected (24 h)"]["value"] >= 1
    assert {"Hold expiry job", "WAL archiving (RPO)", "Restore test (RTO)", "Payment gateway", "WhatsApp"} <= set(by)
    assert client.get("/api/admin/health", headers=h["reservations1"]).status_code == 403


def test_a5_10_forwarded_for_is_not_trusted_without_a_proxy(client):
    from starlette.requests import Request
    from app.routers.booking import client_ip
    req = Request({"type": "http", "headers": [(b"x-forwarded-for", b"1.2.3.4")], "client": ("10.0.0.9", 5000)})
    assert client_ip(req) == "10.0.0.9"                                          # a made-up header is ignored


def test_a19_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
