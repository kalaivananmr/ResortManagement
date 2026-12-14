"""Change requests of 8 Dec 2026.

CR-8  Corporate package: a day outing that takes the whole villa for one day, priced per person with food included,
      minimum and maximum persons, its own times, alcohol rule and terms (sent on WhatsApp and email on confirmation).
CR-9  Security deposit optional at check-in.
CR-10 Guest records are kept: no automatic anonymisation (a guest's own deletion request is still handled).
CR-11 Staff accounts created from the administrator's User access page, visible there at once.

Corporate tests use weeks 205-206: a day outing blocks every room, so no other test may use those days."""
from datetime import timedelta
from decimal import Decimal

import pytest

from tests.booking_helpers import THU, TUE, guest_token, night, room_ids
from tests.conftest import editable
from tests.pay_helpers import order_id, pay, scalar, sql, start

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


@pytest.fixture
def corporate(client, h, current_config):
    """Corporate package switched on: 10 to 60 persons, ₹1,800 each, 09:00-18:00, no alcohol (seed values)."""
    r = client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
                   json=editable(current_config, corporate_enabled=True, corporate_min_persons=10,
                                 corporate_max_persons=60))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def corporate_tax():
    """A 5 % tax rule made for the corporate package (replaces the general ALL rules for it)."""
    sql("INSERT INTO resort_app.tax_rules (resort_id, tax_name, tax_rate, calculation_mode, applies_to, valid_from, "
        "sac_code) SELECT id, 'GST corporate (test)', 5, 'EXCLUSIVE', 'CORPORATE', DATE '2020-01-01', '996334' "
        "FROM resort_app.resorts")
    yield
    sql("UPDATE resort_app.tax_rules SET is_active = false WHERE applies_to = 'CORPORATE'")


def outing(day, persons=20, **kw) -> dict:
    return {"check_in": str(day), "check_out": str(day + timedelta(days=1)), "adults": persons, "child_ages": [],
            "room_ids": [], "whole_resort": True, "package": "CORPORATE", **kw}


# ---------------------------------------------------------------- CR-8 corporate package: settings and price

def test_cr8_corporate_package_is_off_until_switched_on(client):
    r = client.post("/api/quotes", json=outing(night(TUE, 205)))
    assert r.status_code == 422 and "not offered" in r.text


def test_cr8_switching_on_needs_every_corporate_setting(client, h, current_config):
    r = client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
                   json=editable(current_config, corporate_enabled=True, corporate_min_persons=None))
    assert r.status_code == 422 and "corporate package" in r.text
    r = client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
                   json=editable(current_config, corporate_min_persons=30, corporate_max_persons=20))
    assert r.status_code == 422 and "maximum persons" in r.text
    r = client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
                   json=editable(current_config, corporate_check_in_time="18:00:00", corporate_check_out_time="09:00:00"))
    assert r.status_code == 422 and "check-out time" in r.text


def test_cr8_price_is_persons_times_rate_for_one_day_of_the_whole_villa(client, corporate, corporate_tax):
    day = night(TUE, 205)
    q = client.post("/api/quotes", json={**outing(day, 20), "check_out": str(day + timedelta(days=5))}).json()
    assert q["package"] == "CORPORATE" and q["whole_resort"] is True
    assert q["check_out"] == str(day + timedelta(days=1))          # one day, whatever check-out was sent
    assert q["outing"]["start"] == "09:00:00" and q["outing"]["end"] == "18:00:00"
    (line,) = q["lines"]
    assert line["line_type"] == "CORPORATE_PERSON" and D(line["quantity"]) == 20 and D(line["unit_amount"]) == 1800
    assert "food included" in line["description"]
    assert D(q["subtotal"]) == D("36000") and D(q["tax_total"]) == D("1800.00")        # only the 5 % corporate rule
    assert [t["tax_name"] for t in q["tax_summary"]] == ["GST corporate (test)"]
    assert D(q["total"]) == D("37800") and q["available"] is True


def test_cr8_minimum_and_maximum_persons(client, corporate, corporate_tax):
    day = night(TUE, 205)
    low = client.post("/api/quotes", json=outing(day, 5))
    assert low.status_code == 422 and "at least 10 persons" in low.text
    high = client.post("/api/quotes", json=outing(day, 61))
    assert high.status_code == 422 and "at most 60 persons" in high.text
    food = client.post("/api/quotes", json=outing(day, 20, food=[{"service_date": str(day), "meal_type": "LUNCH",
                                                                 "menu_item_id": 1, "quantity": 1}]))
    assert food.status_code == 422


# ---------------------------------------------------------------- CR-8 booking, blocking and confirmation

def test_cr8_corporate_booking_blocks_the_villa_and_sends_its_terms(client, h, R, corporate, corporate_tax):
    day = night(THU, 206)
    token, mobile = guest_token(client)
    r = client.post("/api/holds", headers={"X-Guest-Token": token},
                    json={**outing(day, 25), "full_name": "Acme Team Lead", "email": "lead@acme.example",
                          "accept_terms": True, "whatsapp_opt_in": True})
    assert r.status_code == 201, r.text
    b = r.json()
    ref = b["reference"]
    assert b["package"] == "CORPORATE" and b["outing"]["start"] == "09:00:00" and b["outing"]["persons"] == 25
    assert {t["document"] for t in b["terms_accepted"]} == {"CORPORATE_TERMS", "HOUSE_RULES"}

    # the whole villa is taken for that day: a room on the same night cannot be held
    other, _ = guest_token(client)
    clash = client.post("/api/holds", headers={"X-Guest-Token": other},
                        json={"check_in": str(day), "check_out": str(day + timedelta(days=1)), "room_ids": [R["R1"]],
                              "whole_resort": False, "adults": 2, "child_ages": [], "full_name": "Room Guest",
                              "accept_terms": True})
    assert clash.status_code == 409, clash.text

    res = pay(order_id(start(client, ref, token, "ADVANCE")))
    assert res["webhook"]["outcome"] == "confirmed", res
    rows = {(e, ch): body for e, ch, body in [tuple(x) for x in sql(
        "SELECT n.event_code, n.channel, n.payload->>'body' FROM resort_app.notifications n "
        "JOIN resort_app.bookings b ON b.id = n.booking_id WHERE b.booking_reference = :r", r=ref).all()]}
    assert "corporate day outing" in rows[("BOOKING_CONFIRMED", "WHATSAPP")]
    assert "9:00 AM to 6:00 PM" in rows[("BOOKING_CONFIRMED", "WHATSAPP")]
    for ch in ("WHATSAPP", "EMAIL"):                          # CR-8: terms sent automatically on both
        terms = rows[("CORPORATE_TERMS", ch)]
        assert "Corporate package - terms and conditions" in terms and "₹1,800 per person" in terms
        assert "no alcohol is allowed" in terms and "at least 10 and at most 60 persons" in terms

    # the front desk sees the group leave on the same day
    sql("UPDATE resort_app.bookings SET check_in = (now() AT TIME ZONE 'Asia/Kolkata')::date, check_out = (now() AT TIME ZONE 'Asia/Kolkata')::date + 1, status = 'CHECKED_IN' "
        "WHERE booking_reference = :r", r=ref)
    try:
        fd = client.get("/api/staff/front-desk", headers=h["frontdesk1"]).json()
        assert ref in [d["reference"] for d in fd["departures"]]
    finally:
        sql("UPDATE resort_app.bookings SET status = 'CHECKED_OUT' WHERE booking_reference = :r", r=ref)


def test_cr8_corporate_terms_are_a_document_the_administrator_can_edit(client, h, corporate):
    docs = client.get("/api/booking-documents").json()
    assert docs["CORPORATE_TERMS"]["publishable"] is True
    assert "Alcohol: no alcohol is allowed" in docs["CORPORATE_TERMS"]["rendered"]
    r = client.post("/api/admin/terms/preview", headers=h["admin1"],
                    json={"content": "Alcohol: {{corporate_alcohol_rule}} Times {{corporate_check_in_time}}"})
    assert r.status_code == 200 and "no alcohol" in r.text


# ---------------------------------------------------------------- CR-9 security deposit optional

def test_cr9_check_in_without_a_security_deposit(client, h, R):
    from tests.test_operations import arrive, booked, guests_payload
    ref = booked(client, R)
    arrive(ref)
    r = client.post(f"/api/staff/bookings/{ref}/check-in", headers=h["frontdesk1"],
                    json={"guests": guests_payload(client, h, ref)})
    assert r.status_code == 200, r.text
    assert r.json()["deposit_id"] is None
    out = client.post(f"/api/staff/bookings/{ref}/check-out", headers=h["frontdesk1"], json={})
    assert out.status_code == 200, out.text


# ---------------------------------------------------------------- CR-10 guest records kept

def test_cr10_no_automatic_anonymisation(client, h):
    health = client.get("/api/admin/health", headers=h["admin1"])
    assert health.status_code == 200, health.text
    assert "retention job" not in health.text
    import inspect
    from app import main
    assert "daily_retention(" not in inspect.getsource(main.run_hourly_once)


# ---------------------------------------------------------------- CR-11 staff accounts from the admin page

def test_cr11_admin_creates_a_staff_account_and_sees_it_at_once(client, h):
    ua = client.get("/api/admin/user-access", headers=h["admin1"]).json()
    assert ua["can_create_staff"] is True and "FRONT_DESK" in ua["staff_roles"]
    body = {"username": "cr11.front.desk", "first_name": "Kavya", "last_name": "Desk", "email": "", "role": "FRONT_DESK"}
    assert client.post("/api/admin/staff-users", json=body, headers=h["reservations1"]).status_code == 403
    r = client.post("/api/admin/staff-users", json=body, headers=h["admin1"])
    assert r.status_code == 201, r.text
    out = r.json()
    # 12 Dec 2026: staff get this application's own sign-in with the default password, no Keycloak account.
    assert out["temporary_password"] == "muttram@1" and out["local_sign_in"] is True
    assert out["user"]["roles"] == ["FRONT_DESK"]
    listed = client.get("/api/admin/user-access", headers=h["admin1"]).json()["users"]
    assert "Kavya Desk" in [u["display_name"] for u in listed]          # visible before the first sign-in
    again = client.post("/api/admin/staff-users", json={**body, "username": "CR11.Front.Desk"}, headers=h["admin1"])
    assert again.status_code == 409
    assert scalar("SELECT count(*) FROM resort_app.audit_logs WHERE action = 'STAFF_USER_CREATED' "
                  "AND after_data->>'username' = 'cr11.front.desk'") == 1


def test_admin_deletes_a_staff_user(client, h):
    """Release 1.7.0: a user who never acted is removed; one who signed in (audit log) is switched off. Either
    way the sign-in stops and the user name is free again."""
    def create(name):
        r = client.post("/api/admin/staff-users", headers=h["admin1"],
                        json={"username": name, "first_name": "Del", "last_name": name, "email": "", "role": "ACCOUNTS"})
        assert r.status_code == 201, r.text
        return r.json()["user"]["id"]
    fresh = create("del.fresh")
    assert client.delete(f"/api/admin/staff-users/{fresh}", headers=h["reservations1"]).status_code == 403
    r = client.delete(f"/api/admin/staff-users/{fresh}", headers=h["admin1"])
    assert r.status_code == 200 and r.json()["removed"] is True, r.text
    assert scalar("SELECT count(*) FROM resort_app.users WHERE id = :i", i=fresh) == 0

    used = create("del.used")
    tok = client.post("/api/auth/login", json={"username": "del.used", "password": "muttram@1"}).json()["access_token"]
    r = client.delete(f"/api/admin/staff-users/{used}", headers=h["admin1"])
    assert r.status_code == 200 and r.json()["removed"] is False, r.text
    assert client.get("/api/me", headers={"Authorization": f"Bearer {tok}"}).status_code in (401, 403)
    assert client.post("/api/auth/login", json={"username": "del.used", "password": "muttram@1"}).status_code == 401
    ids = [u["id"] for u in client.get("/api/admin/user-access", headers=h["admin1"]).json()["users"]]
    assert used not in ids and fresh not in ids
    create("del.used")                                                   # the name can be used again
    me = client.get("/api/me", headers=h["admin1"]).json()["user_id"]
    assert client.delete(f"/api/admin/staff-users/{me}", headers=h["admin1"]).status_code == 422
    assert scalar("SELECT count(*) FROM resort_app.audit_logs WHERE action = 'STAFF_USER_DELETED'") >= 2


def test_staff_sign_in_with_the_default_password_without_keycloak(client, h):
    body = {"username": "local.desk", "first_name": "Ravi", "last_name": "Local", "email": "", "role": "FRONT_DESK"}
    created = client.post("/api/admin/staff-users", json=body, headers=h["admin1"])
    assert created.status_code == 201, created.text
    uid = created.json()["user"]["id"]
    assert client.post("/api/auth/login", json={"username": "local.desk", "password": "wrong"}).status_code == 401
    r = client.post("/api/auth/login", json={"username": "Local.Desk", "password": "muttram@1"})
    assert r.status_code == 200, r.text
    hl = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = client.get("/api/me", headers=hl).json()
    assert me["roles"] == ["FRONT_DESK"] and me["local_sign_in"] is True and me["display_name"] == "Ravi Local"
    assert client.get("/api/admin/user-access", headers=hl).status_code == 403          # still not an administrator
    # The person changes the password; the administrator can set it back to the default.
    ch = client.post("/api/auth/change-password", headers=hl,
                     json={"current_password": "muttram@1", "new_password": "Desk-pass-2026"})
    assert ch.status_code == 200, ch.text
    assert client.post("/api/auth/login", json={"username": "local.desk", "password": "muttram@1"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "local.desk", "password": "Desk-pass-2026"}).status_code == 200
    assert client.post(f"/api/admin/staff-users/{uid}/reset-password", headers=h["reservations1"]).status_code == 403
    rs = client.post(f"/api/admin/staff-users/{uid}/reset-password", headers=h["admin1"])
    assert rs.status_code == 200 and rs.json()["password"] == "muttram@1"
    assert client.post("/api/auth/login", json={"username": "local.desk", "password": "muttram@1"}).status_code == 200
    # Keycloak administrators have no password here; a forged token is refused.
    assert client.post("/api/auth/change-password", headers=h["admin1"],
                       json={"current_password": "x", "new_password": "12345678"}).status_code == 409
    assert client.get("/api/me", headers={"Authorization": "Bearer " + r.json()["access_token"][:-4] + "AAAA"}).status_code == 401
    sql("UPDATE resort_app.users SET is_active = FALSE WHERE id = :i", i=uid)
    assert client.get("/api/me", headers=hl).status_code == 403                         # switched off at once
    assert client.post("/api/auth/login", json={"username": "local.desk", "password": "muttram@1"}).status_code == 403
