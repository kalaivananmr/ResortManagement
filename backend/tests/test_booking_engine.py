"""Phase 2 booking engine: availability, holds, OTP, hold-abuse limits, date blocks
(A5.1-A5.5, A5.7, A5.10, A5.11, A16, B8.1, B8.2, B8.6, B8.8, B12)."""
import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app.db import SessionLocal
from app.main import run_expiry_once
from app.models import Resort
from app.services import holds
from app.services.pricing import StayRequest
from tests.booking_helpers import (FRI, THU, TUE, guest_token, hold, new_mobile, night, room_ids, stay)

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def test_db001_one_night_hold_creates_pending_booking(client, h, R):
    """DB-001 / A16-2: valid one-night hold -> HELD allocation + PENDING_PAYMENT booking."""
    r = hold(client, stay(night(TUE, 1), rooms=[R["R1"]]))
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "PENDING_PAYMENT" and b["allocation"]["status"] == "HELD"
    assert b["nights"] == 1 and [x["code"] for x in b["rooms"]] == ["R1"]
    assert 1790 <= b["allocation"]["seconds_left"] <= 1800        # item 12 (decided): 30-minute hold
    assert D(str(b["price"]["total"])) == D("4200")                # 4,000 + 5% GST
    assert b["payment"]["state"] == "NOT_PAID"
    staff = client.get(f"/api/staff/bookings/{b['reference']}", headers=h["reservations1"]).json()
    assert staff["history"][0]["new_status"] == "PENDING_PAYMENT"


def test_db002_multi_night_half_open_range(client, R, migrator_engine):
    """DB-002 / A5.1: Thu-Sun is 3 nights; stored as [check_in, check_out)."""
    ci = night(THU, 2)
    r = hold(client, stay(ci, nights=3, rooms=[R["R2"]]))
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["nights"] == 3
    with migrator_engine.connect() as c:
        rng = c.execute(text("SELECT lower(a.stay_dates), upper(a.stay_dates), lower_inc(a.stay_dates), "
                             "upper_inc(a.stay_dates) FROM resort_app.bookings b JOIN resort_app.inventory_allocations a "
                             "ON a.id = b.inventory_allocation_id WHERE b.booking_reference = :r"),
                        {"r": b["reference"]}).one()
    assert (rng[0], rng[1], rng[2], rng[3]) == (ci, ci + timedelta(days=3), True, False)
    rates = [D(str(ln["unit_amount"])) for ln in b["price"]["lines"]]
    assert rates == [D("4000"), D("5000"), D("5000")]               # Thu weekday, Fri + Sat weekend
    assert D(str(b["price"]["total"])) == D("14700")


def test_db003_concurrent_holds_only_one_succeeds(client, R):
    """DB-003 / A16-20: five customers try to hold the same room and night at the same moment."""
    ci = night(TUE, 3)
    req = StayRequest(check_in=ci, check_out=ci + timedelta(days=1), adults=2, room_ids=[R["R3"]])
    barrier, results = threading.Barrier(5), []

    def attempt(i):
        db = SessionLocal()
        try:
            resort = db.query(Resort).first()
            cust = holds.find_or_create_customer(db, resort, new_mobile(), f"Racer {i}", None, verified=True)
            db.commit()
            barrier.wait()
            holds.create_hold(db, resort, req, cust, holds.HoldContext("WEB", "CUSTOMER", None, True), True)
            db.commit()
            results.append(201)
        except HTTPException as e:
            db.rollback()
            results.append(e.status_code)
        finally:
            db.close()

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [201, 409, 409, 409, 409]


def test_rooms_rent_separately_and_whole_resort_needs_all_rooms(client, R):
    """Decision 28 Nov 2026: different rooms can be let on the same night; a whole-resort
    booking needs every room free."""
    ci = night(TUE, 4)
    assert hold(client, stay(ci, rooms=[R["R1"]])).status_code == 201
    assert hold(client, stay(ci, rooms=[R["R2"]])).status_code == 201        # other room, same night
    whole = hold(client, stay(ci, rooms=[], adults=6, whole=True))
    assert whole.status_code == 409 and "not available" in whole.text
    cal = client.get(f"/api/availability?start={ci}&days=1").json()["calendar"][0]
    assert [cal["rooms"][str(R[k])]["status"] for k in ("R1", "R2", "R3")] == ["UNAVAILABLE", "UNAVAILABLE", "FREE"]
    assert cal["whole_resort_free"] is False


def test_whole_resort_hold_blocks_single_rooms(client, R):
    ci = night(TUE, 5)
    w = hold(client, stay(ci, rooms=[], adults=6, whole=True))
    assert w.status_code == 201, w.text
    assert w.json()["whole_resort"] is True and len(w.json()["rooms"]) == 3
    assert hold(client, stay(ci, rooms=[R["R3"]])).status_code == 409


def test_db004_adjacent_stays_allowed(client, R):
    """DB-004: check-out day equals the next check-in day."""
    ci = night(TUE, 6)
    assert hold(client, stay(ci, nights=1, rooms=[R["R1"]])).status_code == 201
    assert hold(client, stay(ci + timedelta(days=1), nights=1, rooms=[R["R1"]])).status_code == 201


def test_db005_expired_hold_releases_rooms(client, h, R, migrator_engine):
    """DB-005 / A16-4: a hold not paid in time becomes EXPIRED and the room is free again."""
    ci = night(TUE, 7)
    b = hold(client, stay(ci, rooms=[R["R2"]])).json()
    with migrator_engine.begin() as c:
        c.execute(text("UPDATE resort_app.inventory_allocations SET hold_expires_at = now() - interval '1 second' "
                       "WHERE id = (SELECT inventory_allocation_id FROM resort_app.bookings WHERE booking_reference=:r)"),
                  {"r": b["reference"]})
    run_expiry_once()
    after = client.get(f"/api/staff/bookings/{b['reference']}", headers=h["reservations1"]).json()
    assert after["status"] == "EXPIRED" and after["allocation"]["status"] == "EXPIRED"
    assert after["history"][-1]["change_reason"] == "Hold expired without verified payment"
    cal = client.get(f"/api/availability?start={ci}&days=1").json()["calendar"][0]
    assert cal["rooms"][str(R["R2"])]["status"] == "FREE"
    assert hold(client, stay(ci, rooms=[R["R2"]])).status_code == 201


def test_db008_guests_exceed_room_capacity(client, R):
    """DB-008: 5 guests do not fit a 4-guest room; 2 rooms take them."""
    ci = night(TUE, 8)
    q = client.post("/api/quotes", json=stay(ci, rooms=[R["R1"]], adults=5))
    assert q.status_code == 422 and "exceeds the 4 guests" in q.json()["detail"]["message"]
    q2 = client.post("/api/quotes", json=stay(ci, rooms=[R["R1"], R["R2"]], adults=5))
    assert q2.status_code == 200


def test_db013_invalid_checkout_rejected(client, R):
    ci = night(TUE, 9)
    body = stay(ci, rooms=[R["R1"]])
    body["check_out"] = str(ci)
    r = client.post("/api/quotes", json=body)
    assert r.status_code == 422 and "after the check-in" in r.text


def test_past_dates_and_booking_window_rejected(client, R):
    from tests.booking_helpers import resort_today
    r = client.post("/api/quotes", json=stay(resort_today() - timedelta(days=1), rooms=[R["R1"]]))
    assert r.status_code == 422 and "in the past" in r.text
    r = client.post("/api/quotes", json=stay(night(TUE, 230), rooms=[R["R1"]]))  # beyond the session window (1500 days)
    assert r.status_code == 422 and "days ahead" in r.text
    r = client.post("/api/quotes", json=stay(night(TUE, 10), nights=15, rooms=[R["R1"]]))
    assert r.status_code == 422 and "Maximum stay is 14" in r.text


def test_booking_window_120_days_decided(client, h, R, current_config):
    """D-38 answer (28 Nov 2026): guests can book up to 120 days in advance (admin setting)."""
    from tests.booking_helpers import resort_today
    from tests.conftest import editable
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, max_advance_booking_days=120))
    day120 = resort_today() + timedelta(days=120)
    ok = client.post("/api/quotes", json=stay(day120, rooms=[R["R3"]]))
    late = client.post("/api/quotes", json=stay(day120 + timedelta(days=1), rooms=[R["R3"]]))
    assert ok.status_code == 200, ok.text
    assert late.status_code == 422 and "at most 120 days ahead" in late.text


def test_db015_customer_cannot_see_another_customers_booking(client, R):
    b = hold(client, stay(night(TUE, 11), rooms=[R["R3"]])).json()
    other, _ = guest_token(client)
    assert client.get(f"/api/bookings/{b['reference']}", headers={"X-Guest-Token": other}).status_code == 404


def test_db016_second_active_hold_rejected_429(client, R):
    """DB-016 / A16-22: maximum one active hold per customer (configured)."""
    token, _ = guest_token(client)
    assert hold(client, stay(night(TUE, 12), rooms=[R["R1"]]), token).status_code == 201
    second = hold(client, stay(night(TUE, 13), rooms=[R["R1"]]), token)
    assert second.status_code == 429 and "active hold" in second.text


def test_db017_web_hold_requires_verified_mobile(client, R):
    """DB-017 / A16-21: no OTP session -> rejected; forged session -> rejected."""
    body = {**stay(night(TUE, 14), rooms=[R["R1"]]), "full_name": "No OTP", "accept_terms": True}
    assert client.post("/api/holds", json=body).status_code == 401
    assert client.post("/api/holds", json=body, headers={"X-Guest-Token": "forged.token.value"}).status_code == 401


def test_hold_requires_terms_acceptance_and_records_it(client, h, R, migrator_engine):
    """A5.11 / A16-25: the terms version accepted is recorded with the exact text shown."""
    token, _ = guest_token(client)
    body = stay(night(TUE, 15), rooms=[R["R2"]])
    assert hold(client, body, token, accept_terms=False).status_code == 422
    b = hold(client, body, token).json()
    assert {t["document"] for t in b["terms_accepted"]} == {"TERMS", "HOUSE_RULES"}
    with migrator_engine.connect() as c:
        txt = c.execute(text("SELECT a.rendered_content FROM resort_app.booking_terms_acceptance a JOIN "
                             "resort_app.terms_versions t ON t.id = a.terms_version_id JOIN resort_app.bookings b ON "
                             "b.id = a.booking_id WHERE b.booking_reference = :r AND t.document_type = 'HOUSE_RULES'"),
                        {"r": b["reference"]}).scalar()
    assert "{{" not in txt and "Pool Hours: 7:00 AM – 8:00 PM" in txt


def test_idempotency_key_returns_same_booking(client, R):
    token, _ = guest_token(client)
    body = {**stay(night(TUE, 16), rooms=[R["R3"]]), "full_name": "Retry Guest", "accept_terms": True}
    hdr = {"X-Guest-Token": token, "Idempotency-Key": "test-idem-0001"}
    a = client.post("/api/holds", json=body, headers=hdr)
    b = client.post("/api/holds", json=body, headers=hdr)
    assert a.status_code == 201 and b.status_code == 201
    assert a.json()["reference"] == b.json()["reference"]


def test_db062_ages_12_and_13_at_booking(client, R):
    """DB-062 / A16-29c: a 'child' aged 13 is counted as an adult; 12 is a child."""
    q = client.post("/api/quotes", json=stay(night(TUE, 17), rooms=[R["R1"]], adults=1, child_ages=[12, 13]))
    assert q.status_code == 200, q.text
    assert q.json()["guests"]["adults"] == 2 and q.json()["guests"]["children"] == 1


def test_hold_limit_per_customer_per_day(client, h, R, current_config):
    """A5.10: holds per customer in 24 h are limited (configured)."""
    from tests.conftest import editable
    cid = current_config["id"]
    client.put(f"/api/admin/configuration/{cid}", json=editable(current_config, holds_per_customer_per_day=1,
                                                                 max_active_holds_per_customer=3),
               headers=h["admin1"])
    token, _ = guest_token(client)
    assert hold(client, stay(night(TUE, 18), rooms=[R["R1"]]), token).status_code == 201
    r = hold(client, stay(night(TUE, 19), rooms=[R["R1"]]), token)
    assert r.status_code == 429 and "24 hours" in r.text


def test_hold_activity_shows_repeated_expired_holds(client, h, R, migrator_engine):
    """A5.10: repeated expired holds by the same customer are visible to staff."""
    token, mobile = guest_token(client)
    for wk in (20, 21):
        b = hold(client, stay(night(TUE, wk), rooms=[R["R3"]]), token).json()
        with migrator_engine.begin() as c:
            c.execute(text("UPDATE resort_app.inventory_allocations SET hold_expires_at = now() - interval '1 s' "
                           "WHERE id = (SELECT inventory_allocation_id FROM resort_app.bookings "
                           "WHERE booking_reference = :r)"), {"r": b["reference"]})
        run_expiry_once()
    rows = client.get("/api/staff/hold-activity", headers=h["frontdesk1"]).json()
    me = next(r for r in rows if r["mobile"] == mobile)
    assert me["expired_holds"] == 2


# ---------------------------------------------------------------- OTP (A5.5, D-16)

def test_otp_wrong_code_attempts_and_lockout(client):
    m = new_mobile()
    client.post("/api/auth/otp/request", json={"mobile": m})
    for left in (4, 3, 2, 1, 0):
        r = client.post("/api/auth/otp/verify", json={"mobile": m, "code": "000000"})
        assert r.status_code == 400 and f"{left} attempt(s) left" in r.text
    r = client.post("/api/auth/otp/verify", json={"mobile": m, "code": "000000"})
    assert r.status_code == 429


def test_otp_request_rate_limited_per_mobile(client):
    m = new_mobile()
    codes = [client.post("/api/auth/otp/request", json={"mobile": m}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


def test_otp_mobile_number_normalised_and_validated(client):
    assert client.post("/api/auth/otp/request", json={"mobile": "12345678"}).status_code == 422
    r = client.post("/api/auth/otp/request", json={"mobile": "98765 01234"})
    assert r.status_code == 200 and r.json()["mobile"] == "+919876501234"


def test_otp_code_is_not_stored(client, migrator_engine):
    m = new_mobile()
    code = client.post("/api/auth/otp/request", json={"mobile": m}).json()["dev_code"]
    with migrator_engine.connect() as c:
        stored = c.execute(text("SELECT code_hash FROM resort_app.otp_challenges WHERE mobile_e164 = :m"),
                           {"m": m}).scalar()
    assert code not in stored and len(stored) == 64


def test_otp_sent_by_dummy_sms_and_recorded_without_code(client, h, migrator_engine):
    """Until an SMS provider is configured, the dummy sender 'sends' the OTP: it is recorded in the
    notification outbox as SENT, never delivered to a phone, and the code is not stored."""
    m = new_mobile()
    r = client.post("/api/auth/otp/request", json={"mobile": m}).json()
    assert r["delivery"]["channel"] == "SMS" and r["delivery"]["provider"] == "dummy"
    assert r["delivery"]["delivered_to_phone"] is False and r["delivery"]["message_id"].startswith("dummy-")
    with migrator_engine.connect() as c:
        row = c.execute(text("SELECT status, payload::text, provider_message_id FROM resort_app.notifications "
                             "WHERE provider_message_id = :i"), {"i": r["delivery"]["message_id"]}).one()
    assert row[0] == "SENT" and r["dev_code"] not in row[1] and m not in row[1]
    out = client.get("/api/admin/sms-outbox", headers=h["admin1"]).json()
    assert out["provider"] == "dummy" and out["items"][0]["provider_message_id"] == r["delivery"]["message_id"]
    assert client.get("/api/admin/sms-outbox", headers=h["reservations1"]).status_code == 403


# ---------------------------------------------------------------- staff bookings (A5.5, A11, A16-16/18)

def test_staff_phone_booking_uses_same_price_and_records_staff(client, h, R):
    ci = night(TUE, 22)
    body = stay(ci, rooms=[R["R1"]], adults=2, child_ages=[8, 4])
    web = client.post("/api/quotes", json=body).json()
    r = client.post("/api/staff/bookings", headers=h["reservations1"],
                    json={**body, "full_name": "Phone Guest", "mobile": new_mobile(), "channel": "VOICE",
                          "terms_read_to_guest": True})
    assert r.status_code == 201, r.text
    b = r.json()
    assert D(str(b["price"]["total"])) == D(str(web["total"])) == D("4570")
    assert b["channel"] == "VOICE" and b["customer"]["mobile_verified"] is False
    assert b["created_by_user_id"] is not None
    assert {t["accepted_by"] for t in b["terms_accepted"]} == {"STAFF_VERBAL"}


def test_whatsapp_number_counts_as_verified(client, h, R):
    r = client.post("/api/staff/bookings", headers=h["reservations1"],
                    json={**stay(night(TUE, 23), rooms=[R["R2"]]), "full_name": "WA Guest", "mobile": new_mobile(),
                          "channel": "WHATSAPP", "terms_read_to_guest": True})
    assert r.status_code == 201 and r.json()["customer"]["mobile_verified"] is True


def test_guest_account_cannot_use_staff_booking_endpoints(client, h, R):
    body = {**stay(night(TUE, 24), rooms=[R["R1"]]), "full_name": "X", "mobile": new_mobile(), "channel": "VOICE",
            "terms_read_to_guest": True}
    assert client.post("/api/staff/bookings", json=body, headers=h["guest1"]).status_code == 403
    assert client.get("/api/staff/availability?start=2027-01-01", headers=h["guest1"]).status_code == 403
    assert client.post("/api/staff/date-blocks", headers=h["guest1"],
                       json={"start_date": "2027-03-01", "end_date": "2027-03-02", "reason": "test"}).status_code == 403


# ---------------------------------------------------------------- date blocks (A5.7, A16-23, DB-018)

def test_db018_block_over_booking_rejected_with_reference(client, h, R):
    ci = night(TUE, 25)
    b = hold(client, stay(ci, rooms=[R["R1"]])).json()
    r = client.post("/api/staff/date-blocks", headers=h["frontdesk1"],
                    json={"start_date": str(ci), "end_date": str(ci), "reason": "Maintenance"})
    assert r.status_code == 409
    assert b["reference"] in r.json()["detail"]["conflicts"]


def test_date_block_prevents_booking_until_released(client, h, R):
    ci = night(TUE, 26)
    blk = client.post("/api/staff/date-blocks", headers=h["frontdesk1"],
                      json={"start_date": str(ci), "end_date": str(ci + timedelta(days=1)),
                            "room_ids": [R["R2"]], "reason": "Plumbing repair"})
    assert blk.status_code == 201, blk.text
    assert hold(client, stay(ci + timedelta(days=1), rooms=[R["R2"]])).status_code == 409
    assert hold(client, stay(ci, rooms=[R["R1"]])).status_code == 201          # other room unaffected
    cal = client.get(f"/api/staff/availability?start={ci}&days=1", headers=h["frontdesk1"]).json()
    cell = cal["calendar"][0]["rooms"][str(R["R2"])]
    assert cell["status"] == "BLOCKED" and cell["reason"] == "Plumbing repair"
    assert client.delete(f"/api/staff/date-blocks/{blk.json()['id']}", headers=h["frontdesk1"]).status_code == 200
    assert hold(client, stay(ci + timedelta(days=1), rooms=[R["R2"]])).status_code == 201
    audit = client.get("/api/admin/audit-logs?entity_name=date_block", headers=h["admin1"]).json()["items"]
    assert {"CREATE", "RELEASE"} <= {a["action"] for a in audit}
