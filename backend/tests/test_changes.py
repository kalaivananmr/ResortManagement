"""Phase 4: cancellation, refunds by policy, resort cancellation, guest requests and date change
(A5.6, A5.7, A7, A16-9/10/24/29/36, B8.4, B8.5, B12) with the decisions of 28-29 Nov 2026:
tiers 100/75/50/25 admin-set and none after check-in (item 4); refund = tier % of stay charges before
tax + food in full, never the advance (item 5, A7.3); resort cancellation refunds fully paid bookings
by the configured % (D-18); all refunds need Administrator approval (D-29); date-change horizon from
the booking date (D-17g); no original rate -> the administrator enters a price (D-17l).

Seed: room weekday 4,000 / weekend 5,000 + 5% GST; advance 1,000; change fee FIXED 500; max 2 changes;
horizon 6 months; policy >=168 h 100%, 72-168 h 75%, 24-72 h 50%, <24 h 25%."""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app.services import gateway as gw
from app.services.cancellation import pick_tier
from tests.booking_helpers import guest_token, room_ids
from tests.conftest import editable
from tests.pay_helpers import fresh, order_id, pay, scalar, sql, staff_view, start, web_hold

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def amt(x) -> Decimal:
    return D(str(x))


_next_day: dict[str, date] = {}


def slot(R, room: str, weekend: bool | None = None, nights: int = 1) -> dict:
    """A free stay for one room: each room walks forward through its own dates (weeks 130+, after the shared slots of fresh()), so date-change
    tests never meet other tests' bookings. `weekend` picks a Friday/Saturday (True) or other night (False)."""
    from tests.booking_helpers import night
    d = _next_day.get(room) or night(0, 130)
    while weekend is not None and (d.isoweekday() % 7 in (5, 6)) != weekend:
        d += timedelta(days=1)
    _next_day[room] = d + timedelta(days=nights + 1)
    return {"check_in": str(d), "check_out": str(d + timedelta(days=nights)), "room_ids": [R[room]],
            "whole_resort": False, "adults": 2, "child_ages": []}


def booked(client, R, option="FULL", stay=None):
    b, token = web_hold(client, stay or slot(R, "R1", weekend=False))
    pay(order_id(start(client, b["reference"], token, option)))
    return b["reference"], token


def move_check_in(ref: str, days_from_today: int, nights: int = 1):
    sql("UPDATE resort_app.bookings SET check_in = (now() AT TIME ZONE 'Asia/Kolkata')::date + :d, check_out = (now() AT TIME ZONE 'Asia/Kolkata')::date + :d + :n "
        "WHERE booking_reference = :r", d=days_from_today, n=nights, r=ref)


# ---------------------------------------------------------------- tiers (item 4, DB-022)

TIERS = [{"tier": 1, "min_hours": "168", "max_hours": None, "refund_percentage": "100"},
         {"tier": 2, "min_hours": "72", "max_hours": "168", "refund_percentage": "75"},
         {"tier": 3, "min_hours": "24", "max_hours": "72", "refund_percentage": "50"},
         {"tier": 4, "min_hours": "0", "max_hours": "24", "refund_percentage": "25"}]


@pytest.mark.parametrize("hours,tier", [("400", 1), ("168", 1), ("167.99", 2), ("72", 2), ("71.5", 3),
                                        ("24", 3), ("23.99", 4), ("0", 4), ("-5", 4)])
def test_db022_tier_boundaries_go_to_the_more_generous_tier(hours, tier):
    """Item 4: a cancellation exactly on a boundary gets the more generous tier."""
    assert pick_tier(TIERS, D(hours))["tier"] == tier


# ---------------------------------------------------------------- cancellation (A7, B8.4)

def test_a16_10_full_payment_cancelled_early_refund_excludes_advance(client, h, R):
    """DB-011 / A16-10: 100% tier on ₹4,000 stay charges; capped at paid ₹4,200 minus the ₹1,000 advance."""
    ref, _ = booked(client, R)
    p = client.get(f"/api/staff/bookings/{ref}/cancellation-preview", headers=h["reservations1"]).json()
    assert p["tier"]["tier"] == 1 and amt(p["refund_percentage"]) == 100
    assert amt(p["stay_charges_before_tax"]) == D("4000") and amt(p["refund"]) == D("3200")
    assert amt(p["non_refundable"]) == D("1000")
    r = client.post(f"/api/staff/bookings/{ref}/cancel", headers=h["reservations1"],
                    json={"reason": "Guest called to cancel"})
    assert r.status_code == 200, r.text
    v = staff_view(client, h, ref)
    assert v["status"] == "CANCELLED" and v["allocation"]["status"] == "RELEASED"
    assert v["cancelled_by"] == "STAFF_FOR_CUSTOMER"
    pd = v["payment_detail"]
    assert pd["state"] == "REFUND_DUE" and pd["refunds"][0]["status"] == "PENDING"
    assert pd["refunds"][0]["type"] == "CANCELLATION"
    body = scalar("SELECT payload->>'body' FROM resort_app.notifications WHERE event_code = 'BOOKING_CANCELLED' "
                  "AND booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r) LIMIT 1", r=ref)
    assert "Refund: ₹3,200" in body and "Non-refundable: ₹1,000" in body         # A7.6: guest told
    ok = client.post(f"/api/admin/refunds/{r.json()['refund_ids'][0]}/decide", headers=h["admin1"],
                     json={"approve": True})
    assert ok.json()["status"] == "SUCCESS"
    pd = staff_view(client, h, ref)["payment_detail"]
    assert pd["state"] == "PARTIALLY_REFUNDED" and amt(pd["amount_refunded"]) == D("3200")


def test_cancelled_dates_are_free_again(client, h, R):
    stay = slot(R, "R2", weekend=False)
    ref, _ = booked(client, R, stay=stay)
    client.post(f"/api/staff/bookings/{ref}/cancel", headers=h["frontdesk1"], json={"reason": "Change of plans"})
    b2, _ = web_hold(client, stay)
    assert b2["status"] == "PENDING_PAYMENT"


def test_tier_by_time_before_check_in(client, h, R):
    """Check-in in 2 days (24-72 h) -> tier 3, 50% of ₹4,000 = ₹2,000."""
    ref, _ = booked(client, R)
    move_check_in(ref, 2)
    p = client.get(f"/api/staff/bookings/{ref}/cancellation-preview", headers=h["reservations1"]).json()
    assert p["tier"]["tier"] == 3 and amt(p["refund"]) == D("2000") and amt(p["non_refundable"]) == D("2200")


def test_advance_only_booking_gets_no_refund(client, h, R):
    """A7.3: the advance is non-refundable whatever the tier."""
    ref, _ = booked(client, R, "ADVANCE")
    p = client.get(f"/api/staff/bookings/{ref}/cancellation-preview", headers=h["reservations1"]).json()
    assert p["tier"]["tier"] == 1 and amt(p["refund"]) == 0 and amt(p["non_refundable"]) == D("1000")


def test_item4_no_cancellation_after_check_in(client, h, R):
    ref, _ = booked(client, R)
    sql("UPDATE resort_app.bookings SET status = 'CHECKED_IN' WHERE booking_reference = :r", r=ref)
    r = client.get(f"/api/staff/bookings/{ref}/cancellation-preview", headers=h["reservations1"])
    assert r.status_code == 409 and "checked in" in r.text


def test_d29_refund_takes_most_recent_payment_first(client, h, R):
    """Advance ₹1,000 online + balance ₹3,200 at the desk -> the ₹3,200 refund comes from the balance payment."""
    ref, _ = booked(client, R, "ADVANCE")
    off = client.post(f"/api/staff/bookings/{ref}/offline-payments", headers=h["frontdesk1"],
                      json={"amount": "3200", "method": "CASH"}).json()
    client.post(f"/api/staff/offline-payments/{off['id']}/verify", headers=h["accounts1"], json={"approve": True})
    p = client.get(f"/api/staff/bookings/{ref}/cancellation-preview", headers=h["reservations1"]).json()
    assert [(a["payment_id"], amt(a["amount"])) for a in p["allocation"]] == [(off["id"], D("3200"))]
    c = client.post(f"/api/staff/bookings/{ref}/cancel", headers=h["reservations1"], json={"reason": "Illness"}).json()
    ok = client.post(f"/api/admin/refunds/{c['refund_ids'][0]}/decide", headers=h["admin1"], json={"approve": True})
    assert ok.json()["status"] == "SUCCESS"                       # cash refund recorded at the desk


def test_d18_resort_cancellation(client, h, R):
    """D-18: fully paid -> configured % (100) of everything paid, advance included; advance only -> nothing."""
    full, _ = booked(client, R, "FULL")
    adv, _ = booked(client, R, "ADVANCE")
    pf = client.get(f"/api/staff/bookings/{full}/cancellation-preview?by=RESORT", headers=h["frontdesk1"]).json()
    pa = client.get(f"/api/staff/bookings/{adv}/cancellation-preview?by=RESORT", headers=h["frontdesk1"]).json()
    assert amt(pf["refund"]) == D("4200") and amt(pa["refund"]) == 0
    r = client.post(f"/api/staff/bookings/{full}/cancel", headers=h["frontdesk1"],
                    json={"by": "RESORT", "reason": "Flooding at the property"})
    assert r.status_code == 200
    v = staff_view(client, h, full)
    assert v["cancelled_by"] == "RESORT" and v["cancellation_reason"] == "Flooding at the property"


def test_db061_guest_cannot_cancel(client, h, R):
    ref, token = booked(client, R)
    assert client.post(f"/api/staff/bookings/{ref}/cancel", headers=h["guest1"], json={"reason": "x" * 5}).status_code == 403
    assert client.post(f"/api/staff/bookings/{ref}/cancel", headers={"X-Guest-Token": token},
                       json={"reason": "x" * 5}).status_code == 401


def test_guest_request_goes_to_staff(client, h, R):
    """A7.6: a guest asks; employees act."""
    ref, token = booked(client, R)
    r = client.post(f"/api/bookings/{ref}/requests", headers={"X-Guest-Token": token},
                    json={"request_type": "CANCEL", "message": "Family emergency, please cancel"})
    assert r.status_code == 201
    rows = client.get("/api/staff/requests", headers=h["reservations1"]).json()
    mine = next(x for x in rows if x["booking_reference"] == ref)
    assert mine["request_type"] == "CANCEL" and mine["status"] == "OPEN"
    assert client.post(f"/api/staff/requests/{mine['id']}/close", headers=h["reservations1"]).json()["status"] == "CLOSED"


# ---------------------------------------------------------------- policies (A7.1, A16-9)

def test_a16_9_policy_tiers_validated(client, h):
    base = {"policy_name": "Bad policy", "effective_from": "2027-12-01"}
    gap = client.post("/api/admin/cancellation-policies", headers=h["admin1"], json={**base, "tiers": [
        {"min_hours": 0, "max_hours": 24, "refund_percentage": 0}, {"min_hours": 48, "max_hours": None, "refund_percentage": 100}]})
    assert gap.status_code == 422 and "without gaps" in gap.text
    ten = [{"min_hours": i * 10, "max_hours": (i + 1) * 10 if i < 9 else None, "refund_percentage": 10} for i in range(10)]
    assert client.post("/api/admin/cancellation-policies", headers=h["admin1"],
                       json={**base, "tiers": ten}).status_code == 422                 # DB-009: max 9 tiers
    assert client.post("/api/admin/cancellation-policies", headers=h["reservations1"],
                       json={**base, "tiers": ten[:2]}).status_code == 403


# ---------------------------------------------------------------- date change (A5.6, B8.5, A16-24/36)

def change(client, h, ref, stay, who="admin1", **kw):
    body = {"check_in": stay["check_in"], "check_out": stay["check_out"], "policy_accepted": True, **kw}
    return client.post(f"/api/admin/bookings/{ref}/date-change", headers=h[who], json=body)


def test_db019_date_change_to_free_dates(client, h, R):
    old = slot(R, "R1", weekend=False)
    ref, _ = booked(client, R, stay=old)
    new = slot(R, "R1", weekend=False)
    q = client.post(f"/api/admin/bookings/{ref}/date-change-quote", headers=h["admin1"],
                    json={"check_in": new["check_in"], "check_out": new["check_out"]}).json()
    assert q["available"] and amt(q["fee"]) == D("500") and amt(q["new_total"]) == D("4700")
    assert amt(q["difference"]) == D("500") and not q["missing_rates"]
    r = change(client, h, ref, new)
    assert r.status_code == 200, r.text
    v = staff_view(client, h, ref)
    assert (v["check_in"], v["check_out"]) == (new["check_in"], new["check_out"])
    assert v["date_change_count"] == 1 and v["amendments"][0]["amendment_type"] == "DATES"
    assert any(ln["description"].startswith("Date change fee") for ln in v["price"]["lines"])
    assert v["payment_detail"]["state"] == "ADDITIONAL_DUE" and amt(v["payment_detail"]["amount_due"]) == D("500")
    b2, _ = web_hold(client, old)                                       # old dates released
    assert b2["status"] == "PENDING_PAYMENT"


def test_db020_date_change_to_taken_dates_keeps_booking(client, h, R):
    ref, _ = booked(client, R)
    taken = slot(R, "R1", weekend=False)
    web_hold(client, taken)
    before = staff_view(client, h, ref)
    r = change(client, h, ref, taken)
    assert r.status_code == 409
    after = staff_view(client, h, ref)
    assert (after["check_in"], after["allocation"]["status"]) == (before["check_in"], "CONFIRMED")
    assert after["date_change_count"] == 0


def test_db021_extend_overlapping_own_stay(client, h, R):
    stay = slot(R, "R3", weekend=False, nights=2)
    ref, _ = booked(client, R, stay=stay)
    ext = {"check_in": stay["check_in"],
           "check_out": str(date.fromisoformat(stay["check_out"]) + timedelta(days=1))}
    free = client.get(f"/api/availability?start={ext['check_out']}&days=1").json()["calendar"][0]
    if free["rooms"][str(R["R3"])]["status"] != "FREE":
        pytest.skip("next night taken by another test")
    r = change(client, h, ref, ext)
    assert r.status_code == 200, r.text
    assert staff_view(client, h, ref)["nights"] == 3


def test_db044_dearer_dates_on_fully_paid_booking(client, h, R):
    """DB-044: ADDITIONAL_DUE for the fare difference + fee; old dates released; paid by link."""
    ref, _ = booked(client, R)
    new = slot(R, "R1", weekend=True)
    r = change(client, h, ref, new).json()
    assert amt(r["difference"]) == D("1550")                       # 5,250 + 500 fee - 4,200
    v = staff_view(client, h, ref)
    assert v["payment_detail"]["state"] == "ADDITIONAL_DUE"
    assert any(s["component"] == "ADDITIONAL" and amt(s["amount_due"]) == D("1550") for s in v["payment_detail"]["schedule"])
    link = client.post(f"/api/staff/bookings/{ref}/payment-link", headers=h["frontdesk1"], json={"send_whatsapp": True})
    assert link.status_code == 201 and amt(link.json()["amount"]) == D("1550")
    pay(link.json()["url"].rsplit("/", 1)[1])
    pd = staff_view(client, h, ref)["payment_detail"]
    assert pd["state"] == "FULLY_PAID" and pd["payments"][-1]["kind"] == "ADDITIONAL"


def test_db049_cheaper_dates_no_refund_by_default(client, h, R):
    ref, _ = booked(client, R, stay=slot(R, "R2", weekend=True))      # 5,250 paid
    r = change(client, h, ref, slot(R, "R2", weekend=False)).json()   # 4,200 + 500 = 4,700
    assert amt(r["retained"]) == D("550") and amt(r["refund"]) == 0
    v = staff_view(client, h, ref)
    assert v["payment_detail"]["state"] == "FULLY_PAID" and not v["payment_detail"]["refunds"]
    assert v["amendments"][-1]["lower_cost_refunded"] is False


def test_db050_cheaper_dates_refund_when_switched_on(client, h, R, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, refund_lower_date_change_cost=True))
    ref, _ = booked(client, R, stay=slot(R, "R2", weekend=True))
    r = change(client, h, ref, slot(R, "R2", weekend=False)).json()
    assert amt(r["refund"]) == D("550")
    pd = staff_view(client, h, ref)["payment_detail"]
    assert pd["refunds"][0]["type"] == "DATE_CHANGE" and pd["refunds"][0]["status"] == "SUCCESS"


def test_db051_db052_percentage_fee_kept_on_amendment(client, h, R, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, date_change_fee_type="PERCENT", date_change_fee_value="10"))
    ref, _ = booked(client, R)
    r = change(client, h, ref, slot(R, "R1", weekend=False)).json()
    assert amt(r["fee"]) == D("420")                                 # 10% of the new stay total 4,200
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, date_change_fee_type="FIXED", date_change_fee_value="900"))
    am = staff_view(client, h, ref)["amendments"][0]
    assert amt(am["new_values"]["fee"]) == D("420")                  # DB-052: past amendment unchanged


def test_db045_max_changes_and_cut_off(client, h, R, current_config):
    ref, _ = booked(client, R)
    assert change(client, h, ref, slot(R, "R1", weekend=False)).status_code == 200
    assert change(client, h, ref, slot(R, "R1", weekend=False)).status_code == 200
    third = change(client, h, ref, slot(R, "R1", weekend=False))
    assert third.status_code == 409 and "maximum is 2" in third.text
    ref2, _ = booked(client, R)
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, date_change_cutoff_hours=100000))
    cut = change(client, h, ref2, slot(R, "R1", weekend=False))
    assert cut.status_code == 409 and "hours before check-in" in cut.text


def test_db048_only_administrator_changes_dates(client, h, R):
    ref, token = booked(client, R)
    new = slot(R, "R1", weekend=False)
    for who in ("reservations1", "frontdesk1", "accounts1", "guest1"):
        assert change(client, h, ref, new, who=who).status_code == 403


def test_db054_horizon_counted_from_booking_date(client, h, R, current_config):
    """D-17g (decided): 6 months from the date the booking was made."""
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, date_change_horizon_value=6, date_change_horizon_unit="MONTHS"))
    ref, _ = booked(client, R)
    r = change(client, h, ref, slot(R, "R1", weekend=False))          # weeks 130+ are > 6 months away
    assert r.status_code == 422 and "from the booking date" in r.text


def _rule(client, h, room_id, rule_type):
    rules = client.get("/api/admin/history/pricing_rules", headers=h["admin1"]).json()
    return next(r for r in rules if r["room_id"] == room_id and r["rule_type"] == rule_type and r["superseded_at"] is None)


def test_db056_original_rates_after_price_rise(client, h, R):
    """D-17k: new nights at the price list of the booking date, not today's."""
    ref, _ = booked(client, R, stay=slot(R, "R3", weekend=False))
    old = _rule(client, h, R["R3"], "WEEKDAY")
    keys = ["rule_name", "rule_type", "priority", "valid_from", "valid_to", "day_of_week", "special_date_id",
            "min_nights", "room_id"]
    new = client.put(f"/api/admin/pricing-rules/{old['id']}", headers=h["admin1"],
                     json={**{k: old[k] for k in keys}, "nightly_rate": "6000"}).json()
    try:
        q = client.post(f"/api/admin/bookings/{ref}/date-change-quote", headers=h["admin1"],
                        json=dict(list(slot(R, "R3", weekend=False).items())[:2])).json()
        assert amt(q["lines"][0]["unit_amount"]) == D("4000")
    finally:
        client.put(f"/api/admin/pricing-rules/{new['id']}", headers=h["admin1"],
                   json={**{k: old[k] for k in keys}, "nightly_rate": "4000"})


def test_db059_d17l_no_original_rate_needs_admin_price(client, h, R):
    """D-17l (decided): no guessing; the change is blocked until the administrator enters a price."""
    room = client.post("/api/admin/rooms", headers=h["admin1"], json={
        "room_code": "T7", "room_name": "Seasonal tent", "max_guests": 2, "standard_guest_count": 2,
        "sort_order": 7, "is_active": True}).json()
    start_ = slot(R, "R1")["check_in"]
    first = date.fromisoformat(start_)
    client.post("/api/admin/pricing-rules", headers=h["admin1"], json={
        "rule_name": "Tent season", "rule_type": "BASE", "priority": 10, "valid_from": str(first),
        "valid_to": str(first + timedelta(days=2)), "nightly_rate": "2000", "room_id": room["id"]})
    try:
        b, token = web_hold(client, {"check_in": str(first), "check_out": str(first + timedelta(days=1)),
                                     "room_ids": [room["id"]], "whole_resort": False, "adults": 2, "child_ages": []})
        pay(order_id(start(client, b["reference"], token, "FULL")))
        later = first + timedelta(days=10)
        body = {"check_in": str(later), "check_out": str(later + timedelta(days=1))}
        q = client.post(f"/api/admin/bookings/{b['reference']}/date-change-quote", headers=h["admin1"], json=body).json()
        assert [m["date"] for m in q["missing_rates"]] == [str(later)]
        blocked = change(client, h, b["reference"], body)
        assert blocked.status_code == 422 and "Enter a price" in blocked.text
        ok = change(client, h, b["reference"], body, override_rates={f"{room['id']}:{later}": "2500"})
        assert ok.status_code == 200, ok.text
        lines = staff_view(client, h, b["reference"])["price"]["lines"]
        assert any("rate entered by the administrator" in ln["description"] and amt(ln["unit_amount"]) == D("2500")
                   for ln in lines)
    finally:
        client.put(f"/api/admin/rooms/{room['id']}", headers=h["admin1"], json={
            "room_code": "T7", "room_name": "Seasonal tent", "max_guests": 2, "standard_guest_count": 2,
            "sort_order": 7, "is_active": False})


def test_policy_accepted_required_and_db055_current_policy_applies(client, h, R):
    """D-17h / DB-055: after a change the booking carries the current policy; the old one stays on the amendment."""
    ref, _ = booked(client, R)
    old_policy = staff_view(client, h, ref)["policy"]["id"]
    new_stay = slot(R, "R1", weekend=False)
    nope = change(client, h, ref, new_stay, policy_accepted=False)
    assert nope.status_code == 422 and "accept the current cancellation policy" in nope.text
    today = datetime.now().date()
    created = client.post("/api/admin/cancellation-policies", headers=h["admin1"], json={
        "policy_name": "Stricter policy (test)", "effective_from": str(today),
        "tiers": [{"min_hours": 0, "max_hours": 48, "refund_percentage": 0},
                  {"min_hours": 48, "max_hours": None, "refund_percentage": 90}]})
    if created.status_code == 409:
        pytest.skip("a policy already starts today")
    try:
        assert created.status_code == 201, created.text
        assert change(client, h, ref, new_stay).status_code == 200
        v = staff_view(client, h, ref)
        assert v["policy"]["policy_name"] == "Stricter policy (test)"
        am = v["amendments"][0]
        assert am["new_values"]["policy_id"] == created.json()["id"] and am["old_values"]["policy_id"] == old_policy
    finally:
        sql("UPDATE resort_app.cancellation_policies SET is_active = false WHERE id = :i", i=created.json()["id"])
        sql("UPDATE resort_app.cancellation_policies SET effective_to = NULL WHERE id = :i", i=old_policy)


# ---------------------------------------------------------------- cancelling frees the dates

def _room_status(client, R, ci: str) -> str:
    return client.get(f"/api/availability?start={ci}&days=1").json()["calendar"][0]["rooms"][str(R["R1"])]["status"]


def test_unpaid_booking_cancel_releases_dates_without_policy(client, h, R):
    """Bug fix: cancelling a PENDING_PAYMENT booking (no policy yet) failed with a 500 (chk_confirmed_totals).
    B8.9: it is released instead (EXPIRED, hold RELEASED) and the dates are free at once."""
    s = slot(R, "R1", weekend=False)
    b, _ = web_hold(client, s)
    ref = b["reference"]
    sql("UPDATE resort_app.bookings SET cancellation_policy_id = NULL, cancellation_policy_snapshot = NULL "
        "WHERE booking_reference = :r", r=ref)                       # as for a phone booking awaiting payment
    assert _room_status(client, R, s["check_in"]) != "FREE"
    p = client.get(f"/api/staff/bookings/{ref}/cancellation-preview", headers=h["reservations1"]).json()
    assert p["unpaid"] is True and amt(p["refund"]) == 0 and p["allocation"] == []
    r = client.post(f"/api/staff/bookings/{ref}/cancel", headers=h["reservations1"], json={"reason": "No payment"})
    assert r.status_code == 200, r.text
    v = staff_view(client, h, ref)
    assert v["status"] == "EXPIRED" and v["allocation"]["status"] == "RELEASED"
    assert _room_status(client, R, s["check_in"]) == "FREE"
    web_hold(client, s)                                              # the same dates can be booked again
    body = scalar("SELECT payload->>'body' FROM resort_app.notifications WHERE event_code = 'BOOKING_CANCELLED' "
                  "AND booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r) LIMIT 1", r=ref)
    assert "dates have been released" in body


def test_confirmed_booking_cancel_frees_dates(client, h, R):
    s = slot(R, "R1", weekend=False)
    ref, _ = booked(client, R, stay=s)
    assert _room_status(client, R, s["check_in"]) != "FREE"
    r = client.post(f"/api/staff/bookings/{ref}/cancel", headers=h["reservations1"], json={"reason": "Guest called"})
    assert r.status_code == 200, r.text
    assert _room_status(client, R, s["check_in"]) == "FREE"
    web_hold(client, s)
