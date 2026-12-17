"""Owner and front desk Android apps (change request of 10 Dec 2026).

The apps open without a sign-in: each carries a key (X-App-Key). Owner: every menu except Administration.
Front desk: check-in / check-out, food bill, bill, cash and UPI received, expenses - nothing else."""
from decimal import Decimal

import pytest

from tests.booking_helpers import room_ids
from tests.pay_helpers import scalar, sql, staff_view
from tests.test_operations import arrive, booked, guests_payload

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def issue(client, h, app):
    r = client.post(f"/api/admin/access/mobile-apps/{app}/issue", headers=h["admin1"])
    assert r.status_code == 201, r.text
    return r.json()["key"]


@pytest.fixture(scope="module")
def keys(client, h):
    return {"OWNER": {"X-App-Key": issue(client, h, "OWNER")},
            "FRONT_DESK": {"X-App-Key": issue(client, h, "FRONT_DESK")}}


def test_only_the_administrator_issues_keys(client, h):
    for who in ("reservations1", "frontdesk1", "accounts1"):
        assert client.post("/api/admin/access/mobile-apps/OWNER/issue", headers=h[who]).status_code == 403
    assert client.post("/api/admin/access/mobile-apps/GUEST/issue", headers=h["admin1"]).status_code == 422


def test_key_is_stored_hashed_and_shown_once(client, h, keys):
    key = keys["OWNER"]["X-App-Key"]
    assert key.startswith("lrk_") and len(key) > 40
    stored = sql("SELECT key_hash, key_hint FROM resort_app.app_keys WHERE app_code = 'OWNER' "
                 "AND revoked_at IS NULL").one()
    assert key not in stored.key_hash and stored.key_hint == key[-4:]
    status = {s["app"]: s for s in client.get("/api/admin/access/mobile-apps", headers=h["admin1"]).json()}
    assert status["OWNER"]["active"] and status["OWNER"]["hint"] == key[-4:] and "key" not in status["OWNER"]


def test_owner_app_has_every_menu_except_administration(client, keys):
    me = client.get("/api/me", headers=keys["OWNER"]).json()
    groups = {m["group"] for m in me["menus"]}
    codes = {m["code"] for m in me["menus"]}
    assert "Administration" not in groups
    assert {"dashboard", "front_desk", "availability", "new_booking", "bookings", "offline_payments",
            "reconciliation", "accounts", "reports"} <= codes
    assert me["display_name"] == "Lakshmi Owner"
    assert client.get("/api/finance/accounts/month?month=2021-04", headers=keys["OWNER"]).status_code == 200
    assert client.get("/api/staff/bookings", headers=keys["OWNER"]).status_code == 200
    for path in ("/api/admin/configuration", "/api/admin/user-access", "/api/admin/access/mobile-apps",
                 "/api/admin/audit-logs"):
        assert client.get(path, headers=keys["OWNER"]).status_code == 403, path


def test_front_desk_app_reaches_only_its_pages(client, keys):
    me = client.get("/api/me", headers=keys["FRONT_DESK"]).json()
    assert [m["code"] for m in me["menus"]] == ["front_desk", "expenses"]
    assert "accounts.manage" not in me["permissions"] and "payment.verify_offline" not in me["permissions"]
    fd = keys["FRONT_DESK"]
    assert client.get("/api/staff/front-desk", headers=fd).status_code == 200
    assert client.get("/api/staff/expenses", headers=fd).status_code == 200
    for path in ("/api/staff/bookings", "/api/staff/availability", "/api/staff/overview", "/api/staff/enquiries",
                 "/api/staff/offline-payments", "/api/staff/payment-links", "/api/finance/accounts/month?month=2021-04",
                 "/api/finance/reconciliation", "/api/reports", "/api/staff/kitchen-sheet", "/api/admin/configuration",
                 "/api/staff/whatsapp/summary"):
        r = client.get(path, headers=fd)
        assert r.status_code == 403, path
    assert "front desk app" in client.get("/api/staff/bookings", headers=fd).text
    assert client.post("/api/staff/quotes", headers=fd, json={}).status_code == 403


def test_wrong_and_switched_off_keys_are_refused(client, h):
    assert client.get("/api/me", headers={"X-App-Key": "lrk_not-a-key"}).status_code == 401
    old = issue(client, h, "FRONT_DESK")
    new = issue(client, h, "FRONT_DESK")                                    # a new key replaces the old one
    assert client.get("/api/me", headers={"X-App-Key": old}).status_code == 401
    assert client.get("/api/me", headers={"X-App-Key": new}).status_code == 200
    assert client.post("/api/admin/access/mobile-apps/FRONT_DESK/revoke", headers=h["admin1"]).status_code == 200
    r = client.get("/api/me", headers={"X-App-Key": new})
    assert r.status_code == 401 and "switched off" in r.text
    assert client.post("/api/admin/access/mobile-apps/FRONT_DESK/revoke", headers=h["admin1"]).status_code == 409


@pytest.fixture
def desk(client, h):
    """A front desk key of its own (the test above switches keys off)."""
    return {"X-App-Key": issue(client, h, "FRONT_DESK")}


def test_desk_expenses_own_entries_only_and_same_day_void(client, h, desk):
    from datetime import date
    today = str(date.today())
    mine = client.post("/api/staff/expenses", headers=desk, json={
        "expense_date": today, "category": "GROCERY", "amount": "750", "payment_mode": "CASH", "paid_to": "Shop"})
    assert mine.status_code == 201, mine.text
    other = client.post("/api/finance/accounts/expenses", headers=h["accounts1"], json={
        "expense_date": today, "category": "EB", "amount": "900", "payment_mode": "BANK"}).json()
    page = client.get("/api/staff/expenses", headers=desk).json()
    ids = [e["id"] for e in page["expenses"]]
    assert mine.json()["id"] in ids and other["id"] not in ids                    # only what the desk entered
    assert "income" not in page and "net" not in str(page["totals"])              # no income or profit
    assert page["expenses"][0]["entered_by"] == "Front desk app"
    assert client.post(f"/api/staff/expenses/{other['id']}/void", headers=desk,
                       json={"reason": "not mine"}).status_code == 403
    sql("UPDATE resort_app.expenses SET created_at = created_at - interval '2 days' WHERE id = :i", i=mine.json()["id"])
    late = client.post(f"/api/staff/expenses/{mine.json()['id']}/void", headers=desk, json={"reason": "typo"})
    assert late.status_code == 409
    sql("UPDATE resort_app.expenses SET created_at = now() WHERE id = :i", i=mine.json()["id"])
    ok = client.post(f"/api/staff/expenses/{mine.json()['id']}/void", headers=desk, json={"reason": "typo"})
    assert ok.status_code == 200 and ok.json()["voided_at"]
    client.post(f"/api/finance/accounts/expenses/{other['id']}/void", headers=h["accounts1"], json={"reason": "test"})
    # the staff portal: the administrator has Expenses and can give it to anyone; other roles do not have it
    assert "expenses" not in {m["code"] for m in client.get("/api/me", headers=h["accounts1"]).json()["menus"]}
    assert "expenses" in {m["code"] for m in client.get("/api/me", headers=h["admin1"]).json()["menus"]}


def test_front_desk_stay_check_in_food_cash_and_bill(client, h, R, desk, keys):
    ref = booked(client, R)
    arrive(ref)
    r = client.post(f"/api/staff/bookings/{ref}/check-in", headers=desk,
                    json={"guests": guests_payload(client, h, ref), "deposit": {"method": "CASH"}})
    assert r.status_code == 200, r.text
    assert scalar("SELECT status FROM resort_app.bookings WHERE booking_reference = :r", r=ref) == "CHECKED_IN"
    assert client.get(f"/api/staff/bookings/{ref}", headers=desk).status_code == 200
    assert client.get(f"/api/staff/bookings/{ref}/meals", headers=desk).status_code in (200, 404)
    late = client.post(f"/api/staff/bookings/{ref}/late-check-out", headers=desk)
    assert late.status_code == 200, late.text                              # ₹1,000 now due, guest staying
    due = D(str(staff_view(client, h, ref, "frontdesk1")["payment_detail"]["amount_due"]))
    assert due == D("1000")
    cash = client.post(f"/api/staff/bookings/{ref}/offline-payments", headers=desk,
                       json={"amount": "1000", "method": "CASH"})
    assert cash.status_code == 201, cash.text                              # allowed while CHECKED_IN (10 Dec)
    pid = cash.json()["id"]
    # the desk cannot verify its own cash; the owner app does (a second person)
    assert client.post(f"/api/staff/offline-payments/{pid}/verify", headers=desk, json={}).status_code == 403
    v = client.post(f"/api/staff/offline-payments/{pid}/verify", headers=keys["OWNER"], json={})
    assert v.status_code == 200 and v.json()["status"] == "SUCCESS"
    received = client.get("/api/staff/expenses", headers=desk).json()["received"]
    assert any(p["id"] == pid and p["reference"] == ref and p["method"] == "CASH" for p in received)
    out = client.post(f"/api/staff/bookings/{ref}/check-out", headers=desk, json={"deposit_deduction": "0"})
    assert out.status_code == 200, out.text
    assert out.json()["invoice"]                                           # the bill is made at check-out
    doc = staff_view(client, h, ref, "frontdesk1")["documents"][0]
    printed = client.post(f"/api/staff/invoices/{doc['id']}/print", headers=desk)
    assert printed.status_code == 200, printed.text
