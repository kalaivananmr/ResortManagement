"""Version 1.1 change requests (1 Dec 2026).

CR-1 room types (size, persons per room, number of rooms) and the whole property's type and capacity;
CR-2 user access configuration (the administrator adds or removes each menu for each user, for every menu
     now and in the future);
CR-3 property details: name, address, GST and up to 9 UPI IDs;
CR-4 discount codes generated from a mobile number, with an expiry date; an expired code gives no discount.
CR-5 (monthly availability calendar) is a page change and is tested in the browser (e2e/tests/12-v11.spec.ts).
"""
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app import menus
from tests.booking_helpers import guest_token, new_mobile, night, resort_today, room_ids
from tests.pay_helpers import fresh, scalar, sql

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


@pytest.fixture(scope="module", autouse=True)
def users_known(client, h):
    """Staff users exist in the database once they have signed in once."""
    for u in ("admin1", "reservations1", "frontdesk1", "accounts1"):
        assert client.get("/api/me", headers=h[u]).status_code == 200


# ================================================================ CR-1 room types and whole property

def test_cr1_01_room_type_adds_its_rooms_with_size_and_persons(client, h):
    r = client.post("/api/admin/room-types", headers=h["admin1"], json={
        "type_name": "Deluxe Cottage", "description": "Garden view", "size_sqft": 420, "max_guests": 3,
        "standard_guest_count": 2, "room_count": 2})
    assert r.status_code == 201, r.text
    t = r.json()
    assert (t["type_name"], t["size_sqft"], t["max_guests"], t["room_count"]) == ("Deluxe Cottage", 420, 3, 2)
    rooms = [x for x in client.get("/api/admin/rooms", headers=h["admin1"]).json() if x["room_type_id"] == t["id"]]
    try:
        assert sorted(x["room_code"] for x in rooms) == ["DC1", "DC2"]
        assert {x["room_name"] for x in rooms} == {"Deluxe Cottage 1", "Deluxe Cottage 2"}
        assert all(x["size_sqft"] == 420 and x["max_guests"] == 3 and x["standard_guest_count"] == 2 for x in rooms)
        # The guest booking page shows the type and size of each room.
        pub = {x["code"]: x for x in client.get("/api/rooms").json()}
        assert pub["DC1"]["room_type"] == "Deluxe Cottage" and pub["DC1"]["size_sqft"] == 420
        assert pub["R1"]["room_type"] == "Standard room" and pub["R1"]["size_sqft"] == 250
        # One more room of the type, numbered on.
        more = client.post(f"/api/admin/room-types/{t['id']}/rooms", json={"count": 1}, headers=h["admin1"])
        assert more.status_code == 201, more.text
        assert more.json()[0]["room_code"] == "DC3" and more.json()[0]["room_name"] == "Deluxe Cottage 3"
        listed = next(x for x in client.get("/api/admin/room-types", headers=h["admin1"]).json() if x["id"] == t["id"])
        assert listed["room_count"] == 3
    finally:   # other tests price "all rooms": take the new rooms out of use again
        for x in client.get("/api/admin/rooms", headers=h["admin1"]).json():
            if x["room_type_id"] == t["id"]:
                body = {k: x[k] for k in ("room_code", "room_name", "max_guests", "standard_guest_count", "sort_order",
                                          "room_type_id", "size_sqft")}
                assert client.put(f"/api/admin/rooms/{x['id']}", json={**body, "is_active": False},
                                  headers=h["admin1"]).status_code == 200
        client.put(f"/api/admin/room-types/{t['id']}", headers=h["admin1"], json={
            "type_name": "Deluxe Cottage", "size_sqft": 420, "max_guests": 3, "standard_guest_count": 2,
            "is_active": False})


def test_cr1_02_room_capacity_and_size_can_differ_from_its_type(client, h):
    t = client.post("/api/admin/room-types", headers=h["admin1"], json={
        "type_name": "Family Suite", "size_sqft": 600, "max_guests": 6, "room_count": 0}).json()
    r = client.post("/api/admin/rooms", headers=h["admin1"], json={
        "room_code": "FS9", "room_name": "Family Suite (attic)", "room_type_id": t["id"], "max_guests": 5,
        "size_sqft": 520, "is_active": False})
    assert r.status_code == 201, r.text
    assert (r.json()["max_guests"], r.json()["size_sqft"]) == (5, 520)       # set when the room is added
    # Changing the type later does not change rooms already added.
    e = client.put(f"/api/admin/room-types/{t['id']}", headers=h["admin1"], json={
        "type_name": "Family Suite", "size_sqft": 650, "max_guests": 7})
    assert e.status_code == 200 and e.json()["max_guests"] == 7
    room = next(x for x in client.get("/api/admin/rooms", headers=h["admin1"]).json() if x["room_code"] == "FS9")
    assert (room["max_guests"], room["size_sqft"]) == (5, 520)
    # Rules: a type name once; standard occupancy within the persons per room; an employee cannot add types.
    assert client.post("/api/admin/room-types", headers=h["admin1"], json={
        "type_name": "family suite", "max_guests": 2}).status_code == 409
    assert client.post("/api/admin/room-types", headers=h["admin1"], json={
        "type_name": "Tiny", "max_guests": 2, "standard_guest_count": 3}).status_code == 422
    assert client.post("/api/admin/room-types", headers=h["reservations1"], json={
        "type_name": "Sneaky", "max_guests": 2}).status_code == 403
    audit = scalar("SELECT count(*) FROM resort_app.audit_logs WHERE entity_name = 'room_types' AND action = 'UPDATE' "
                   "AND entity_id = :i", i=str(t["id"]))
    assert audit == 1


def test_cr1_03_whole_property_type_and_capacity(client, h):
    before = client.get("/api/admin/whole-property", headers=h["admin1"]).json()
    assert before["property_type"] == "Villa"   # 9 Dec 2026
    assert before["rooms_capacity"] == sum(x["max_guests"] for x in client.get("/api/rooms").json())
    r = client.put("/api/admin/whole-property", json={"property_type": "Villa", "whole_property_capacity": 10},
                   headers=h["admin1"])
    assert r.status_code == 200, r.text
    try:
        b = client.get("/api/branding").json()
        assert (b["property_type"], b["whole_property_capacity"]) == ("Villa", 10)
        ci = night(2, 190)
        whole = {"check_in": str(ci), "check_out": str(ci + timedelta(days=1)), "room_ids": [], "whole_resort": True,
                 "child_ages": []}
        over = client.post("/api/quotes", json={**whole, "adults": 10, "child_ages": [5]})
        assert over.status_code == 422
        assert "exceeds the 10 guests that the whole villa can hold" in over.text
        ok = client.post("/api/quotes", json={**whole, "adults": 10})
        assert ok.status_code == 200, ok.text
        assert ok.json()["lines"][0]["description"].startswith("Whole villa – ")
        # Single rooms still use the room's own capacity.
        assert client.post("/api/quotes", json={**whole, "whole_resort": False, "room_ids": [room_ids(client)["R1"]],
                                                "adults": 5}).status_code == 422
    finally:
        client.put("/api/admin/whole-property", json={"property_type": "Villa", "whole_property_capacity": None},
                   headers=h["admin1"])
    assert client.put("/api/admin/whole-property", json={"property_type": "", "whole_property_capacity": 5},
                      headers=h["admin1"]).status_code == 422


# ================================================================ CR-2 user access configuration

def _uid(client, h, who: str) -> int:
    return client.get("/api/me", headers=h[who]).json()["user_id"]


def _set(client, h, uid: int, **menus_):
    return client.put(f"/api/admin/user-access/{uid}", json={"menus": menus_}, headers=h["admin1"])


def test_cr2_01_every_menu_listed_with_role_defaults(client, h):
    r = client.get("/api/admin/user-access", headers=h["admin1"])
    assert r.status_code == 200, r.text
    data = r.json()
    assert [m["code"] for m in data["menus"]] == [m.code for m in menus.MENUS]
    assert next(m for m in data["menus"] if m["code"] == "user_access")["label"] == "User access configuration"
    users = {u["display_name"]: u for u in data["users"]}
    resv = next(u for u in users.values() if "RESERVATIONS" in u["roles"])
    assert resv["menus"]["availability"] == {"default": True, "override": None, "has": True, "locked": False}
    assert resv["menus"]["discounts"]["has"] is False
    assert resv["menus"]["user_access"]["locked"] is True              # cannot be given to staff
    admin = next(u for u in users.values() if "ADMIN" in u["roles"])
    assert all(v["has"] for v in admin["menus"].values())
    assert admin["menus"]["user_access"]["locked"] is True             # cannot be taken from an administrator
    assert all(u["is_employee"] for u in data["users"])                # guests are not listed
    assert client.get("/api/admin/user-access", headers=h["reservations1"]).status_code == 403


def test_cr2_02_admin_gives_a_menu_to_one_user(client, h):
    uid = _uid(client, h, "reservations1")
    assert client.get("/api/admin/discounts", headers=h["reservations1"]).status_code == 403
    r = _set(client, h, uid, discounts="GRANT")
    assert r.status_code == 200 and r.json()["menus"]["discounts"]["has"] is True
    try:
        me = client.get("/api/me", headers=h["reservations1"]).json()
        assert "discounts" in [m["code"] for m in me["menus"]] and "discount.manage" in me["permissions"]
        assert client.get("/api/admin/discounts", headers=h["reservations1"]).status_code == 200
        # Only that page: other Administration pages stay closed, and other users are not affected.
        assert client.get("/api/admin/configuration", headers=h["reservations1"]).status_code == 403
        assert client.get("/api/admin/audit-logs", headers=h["reservations1"]).status_code == 403
        assert client.get("/api/admin/discounts", headers=h["frontdesk1"]).status_code == 403
    finally:
        assert _set(client, h, uid, discounts="DEFAULT").json()["menus"]["discounts"]["has"] is False
    assert client.get("/api/admin/discounts", headers=h["reservations1"]).status_code == 403


def test_cr2_03_admin_removes_a_menu_from_one_user(client, h):
    uid = _uid(client, h, "frontdesk1")
    today = resort_today()
    assert client.get(f"/api/staff/availability?start={today}&days=7", headers=h["frontdesk1"]).status_code == 200
    r = _set(client, h, uid, availability="REMOVE", date_blocks="REMOVE")
    assert r.status_code == 200, r.text
    try:
        me = client.get("/api/me", headers=h["frontdesk1"]).json()
        codes = [m["code"] for m in me["menus"]]
        assert "availability" not in codes and "date_blocks" not in codes and "front_desk" in codes
        assert "/availability" in me["denied_paths"]
        denied = client.get(f"/api/staff/availability?start={today}&days=7", headers=h["frontdesk1"])
        assert denied.status_code == 403 and "do not have access to Availability" in denied.text
        assert client.get("/api/staff/date-blocks", headers=h["frontdesk1"]).status_code == 403
        assert client.get("/api/staff/front-desk", headers=h["frontdesk1"]).status_code == 200     # still has it
        assert client.get(f"/api/staff/availability?start={today}&days=7",
                          headers=h["reservations1"]).status_code == 200                           # others keep it
    finally:
        _set(client, h, uid, availability="DEFAULT", date_blocks="DEFAULT")
    assert client.get(f"/api/staff/availability?start={today}&days=7", headers=h["frontdesk1"]).status_code == 200
    audit = scalar("SELECT after_data::text FROM resort_app.audit_logs WHERE entity_name = 'user_menu_access' "
                   "AND entity_id = :u ORDER BY id DESC OFFSET 1 LIMIT 1", u=str(uid))
    assert '"Availability": "removed"' in audit


def test_cr2_04_rules_against_lock_out_and_mistakes(client, h):
    staff, admin = _uid(client, h, "accounts1"), _uid(client, h, "admin1")
    assert _set(client, h, staff, user_access="GRANT").status_code == 422     # only administrators
    assert _set(client, h, admin, user_access="REMOVE").status_code == 422    # no lock-out
    assert _set(client, h, admin, dashboard="REMOVE").status_code == 422
    assert _set(client, h, staff, no_such_menu="GRANT").status_code == 422
    assert _set(client, h, staff, reports="MAYBE").status_code == 422
    guest = _uid(client, h, "guest1")
    assert _set(client, h, guest, availability="GRANT").status_code == 422    # guests have no staff menus
    # Giving a menu the role already has stores nothing.
    assert _set(client, h, staff, reports="GRANT").json()["menus"]["reports"]["override"] is None
    assert scalar("SELECT count(*) FROM resort_app.user_menu_access WHERE user_id = :u", u=staff) == 0


def test_cr2_05_every_menu_has_a_page_route_and_new_menus_appear_automatically():
    """Future menus: a menu is one line in app/menus.py plus its page route; the configuration page and the
    sidebar are built from the registry, so a new menu shows for every user without other changes."""
    app_tsx = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
    routes = set(re.findall(r'<Route path="([^"]+)"', app_tsx))
    missing = [m.path for m in menus.MENUS if m.path not in routes]
    assert not missing, f"menus without a page route: {missing}"
    # A new menu gets its role default and can be given or removed like the others.
    extra = menus.Menu("future_x", "Future page", "Administration", "/admin/future", menus._admin, ("audit.view",),
                       ("/api/admin/future",))
    menus.MENUS.append(extra)
    menus.BY_CODE[extra.code] = extra
    try:
        acc = menus.effective({"FRONT_DESK"}, {"booking.view_all"}, {"future_x": True})
        assert "future_x" in acc.menus and "audit.view" in acc.extra_permissions
        assert menus.path_allowed("/api/admin/future/1", acc.menus) is True
        assert "future_x" not in menus.effective({"FRONT_DESK"}, {"booking.view_all"}, {}).menus
    finally:
        menus.MENUS.remove(extra)
        del menus.BY_CODE[extra.code]


# ================================================================ CR-3 property details and UPI IDs

def _resort_body(client, h) -> dict:
    r = client.get("/api/admin/resort", headers=h["admin1"]).json()
    return {k: r[k] for k in ("name", "timezone", "legal_name", "gstin", "billing_address", "state_name",
                              "invoice_prefix")}


def test_cr3_01_name_address_gst_and_upi_ids(client, h):
    body = _resort_body(client, h)
    ids = [{"upi_id": "LakshmiResort@okaxis", "label": "Main account"}, {"upi_id": "lakshmi.desk@ybl"},
           {"upi_id": "98765-43210@paytm", "label": "Manager"}]
    r = client.put("/api/admin/resort", json={**body, "billing_address": "No. 5 Lake Road, Test Village",
                                               "upi_ids": ids}, headers=h["admin1"])
    assert r.status_code == 200, r.text
    try:
        assert [u["upi_id"] for u in r.json()["upi_ids"]] == ["lakshmiresort@okaxis", "lakshmi.desk@ybl",
                                                               "98765-43210@paytm"]
        b = client.get("/api/branding").json()     # guests see them (no sign-in)
        assert b["property_name"] == body["name"] and b["gstin"] == body["gstin"]
        assert b["address"] == "No. 5 Lake Road, Test Village" and len(b["upi_ids"]) == 3
        assert b["upi_ids"][0] == {"upi_id": "lakshmiresort@okaxis", "label": "Main account"}
        # An older caller that does not send UPI IDs leaves them as they are.
        again = client.put("/api/admin/resort", json=body, headers=h["admin1"])
        assert again.status_code == 200 and len(again.json()["upi_ids"]) == 3
        audit = scalar("SELECT after_data::text FROM resort_app.audit_logs WHERE entity_name = 'resorts' "
                       "AND after_data ? 'upi_ids' ORDER BY id DESC LIMIT 1")
        assert "lakshmi.desk@ybl" in audit
    finally:
        client.put("/api/admin/resort", json={**body, "upi_ids": []}, headers=h["admin1"])


def test_cr3_02_up_to_nine_valid_distinct_upi_ids(client, h):
    body = _resort_body(client, h)
    nine = [{"upi_id": f"resort{i}@okhdfc"} for i in range(9)]
    try:
        assert client.put("/api/admin/resort", json={**body, "upi_ids": nine}, headers=h["admin1"]).status_code == 200
        ten = nine + [{"upi_id": "resort9@okhdfc"}]
        r = client.put("/api/admin/resort", json={**body, "upi_ids": ten}, headers=h["admin1"])
        assert r.status_code == 422 and "at most 9" in r.text
        for bad in ("no-at-sign", "x@", "@bank", "two@@bank", "spa ce@ybl"):
            assert client.put("/api/admin/resort", json={**body, "upi_ids": [{"upi_id": bad}]},
                              headers=h["admin1"]).status_code == 422, bad
        dup = [{"upi_id": "same@ybl"}, {"upi_id": "SAME@ybl"}]
        r = client.put("/api/admin/resort", json={**body, "upi_ids": dup}, headers=h["admin1"])
        assert r.status_code == 422 and "only once" in r.text
        assert client.put("/api/admin/resort", json={**body, "gstin": "BADGST"}, headers=h["admin1"]).status_code == 422
        assert client.put("/api/admin/resort", json={**body, "upi_ids": []},
                          headers=h["reservations1"]).status_code == 403
        # The database also refuses more than 9.
        with pytest.raises(Exception):
            sql("UPDATE resort_app.resorts SET upi_ids = (SELECT jsonb_agg(jsonb_build_object('upi_id', 'a' || g || "
                "'@ybl')) FROM generate_series(1, 10) g)")
    finally:
        client.put("/api/admin/resort", json={**body, "upi_ids": []}, headers=h["admin1"])


# ================================================================ CR-4 mobile-bound, expiring discount codes

def _gen(client, h, mobile: str, **kw):
    body = {"mobile": mobile, "discount_type": "PERCENT", "value": "10", "max_percent": "10",
            "expires_on": str(resort_today() + timedelta(days=30)), **kw}
    return client.post("/api/admin/discounts/generate", json=body, headers=h["admin1"])


def test_cr4_01_code_generated_from_the_mobile_number(client, h):
    mobile = new_mobile()
    r = _gen(client, h, mobile.replace("+91", ""), send_sms=True)      # entered as a 10-digit number
    assert r.status_code == 201, r.text
    d = r.json()
    assert re.fullmatch(rf"M{mobile[-4:]}-[A-HJ-NP-Z2-9]{{4}}", d["code"]), d["code"]
    assert d["customer_mobile_e164"] == mobile and d["expires_on"] == str(resort_today() + timedelta(days=30))
    assert d["generated"] is True and d["max_uses"] == 1 and d["kind"] == "PROMO_CODE"
    assert d["rule_name"] == f"Code for mobile ending {mobile[-4:]}"
    sms = scalar("SELECT payload->>'body' FROM resort_app.notifications WHERE dedupe_key = :k",
                 k=f"discount:{d['id']}:SMS")
    assert d["code"] in sms and "Use it when booking with this mobile number" in sms
    assert _gen(client, h, mobile, expires_on=str(resort_today() - timedelta(days=1))).status_code == 422
    assert _gen(client, h, "12345").status_code == 422
    assert _gen(client, h, mobile, value="20").status_code == 422                 # above its maximum (D-34)
    assert client.post("/api/admin/discounts/generate", headers=h["reservations1"], json={
        "mobile": mobile, "value": "5", "max_percent": "5", "expires_on": str(resort_today())}).status_code == 403


def test_cr4_02_code_works_only_for_its_mobile_number(client, h, R):
    mobile = new_mobile()
    code = _gen(client, h, mobile).json()["code"]
    s = fresh(R, 2)
    # Before the guest's number is known the quote shows the discount, marked as not yet checked.
    q = client.post("/api/quotes", json={**s, "promo_code": code})
    assert q.status_code == 200, q.text
    assert q.json()["discount"]["mobile_bound"] is True and q.json()["discount"]["mobile_checked"] is False
    other = client.post("/api/quotes", json={**s, "promo_code": code, "mobile": new_mobile()})
    assert other.status_code == 422 and "was issued for a different mobile number" in other.text
    # Hold by another (verified) number: refused. By the code's own number: discounted.
    tok_other, _ = guest_token(client)
    bad = client.post("/api/holds", json={**s, "promo_code": code, "full_name": "Other Guest", "accept_terms": True},
                      headers={"X-Guest-Token": tok_other})
    assert bad.status_code == 422 and "different mobile number" in bad.text
    tok, _ = guest_token(client, mobile)
    ok = client.post("/api/holds", json={**s, "promo_code": code, "full_name": "Code Guest", "accept_terms": True},
                     headers={"X-Guest-Token": tok})
    assert ok.status_code == 201, ok.text
    disc = scalar("SELECT discount_amount FROM resort_app.bookings WHERE booking_reference = :r", r=ok.json()["reference"])
    assert disc > 0
    # Generated codes are for one use.
    again = client.post("/api/quotes", json={**fresh(R, 2), "promo_code": code, "mobile": mobile})
    assert again.status_code == 422 and "has been fully used" in again.text


def test_cr4_03_expired_code_gives_no_discount(client, h, R):
    mobile = new_mobile()
    d = _gen(client, h, mobile, expires_on=str(resort_today())).json()      # last day = today: still valid
    s = fresh(R, 2)
    assert client.post("/api/quotes", json={**s, "promo_code": d["code"], "mobile": mobile}).status_code == 200
    sql("UPDATE resort_app.discount_rules SET expires_on = (now() AT TIME ZONE 'Asia/Kolkata')::date - 1 WHERE id = :i", i=d["id"])
    r = client.post("/api/quotes", json={**s, "promo_code": d["code"], "mobile": mobile})
    assert r.status_code == 422 and f"Promo code {d['code']} expired on" in r.text
    tok, _ = guest_token(client, mobile)
    hold = client.post("/api/holds", json={**s, "promo_code": d["code"], "full_name": "Late Guest", "accept_terms": True},
                       headers={"X-Guest-Token": tok})
    assert hold.status_code == 422 and "expired" in hold.text


def test_cr4_04_admin_adds_own_code_with_expiry_date(client, h, R):
    today = resort_today()
    body = {"rule_name": "Diwali walk-in", "kind": "PROMO_CODE", "code": "DIWALI15", "discount_type": "PERCENT",
            "value": "15", "max_percent": "15", "valid_from": str(today), "expires_on": str(today + timedelta(days=5))}
    r = client.post("/api/admin/discounts", json=body, headers=h["admin1"])
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["expires_on"] == str(today + timedelta(days=5)) and r.json()["customer_mobile_e164"] is None
    s = fresh(R, 1)
    q = client.post("/api/quotes", json={**s, "promo_code": "diwali15"})
    assert q.status_code == 200 and q.json()["discount"]["code"] == "DIWALI15"
    # The administrator moves the expiry date back: the code stops working at once.
    e = client.put(f"/api/admin/discounts/{rid}", json={**body, "expires_on": str(today - timedelta(days=1))},
                   headers=h["admin1"])
    assert e.status_code == 200, e.text
    assert "expired on" in client.post("/api/quotes", json={**s, "promo_code": "DIWALI15"}).text
    # A code can also be tied to a number when it is added by hand; an automatic offer cannot.
    m = new_mobile()
    t = client.post("/api/admin/discounts", headers=h["admin1"], json={
        **body, "code": "VIPGUEST", "customer_mobile": m, "expires_on": str(today + timedelta(days=5))})
    assert t.status_code == 201 and t.json()["customer_mobile_e164"] == m
    auto = client.post("/api/admin/discounts", headers=h["admin1"], json={
        **body, "kind": "AUTOMATIC", "code": None, "customer_mobile": m})
    assert auto.status_code == 422
    audit = scalar("SELECT after_data->>'expires_on' FROM resort_app.audit_logs WHERE entity_name = 'discount_rules' "
                   "AND entity_id = :i AND action = 'UPDATE' ORDER BY id DESC LIMIT 1", i=str(rid))
    assert audit == str(today - timedelta(days=1))
