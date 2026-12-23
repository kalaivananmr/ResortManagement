"""Phase 6 food (A8, A16-11..14, A16-30, A21 kitchen sheet, B6.8, B6.12.7, DB-010/030/031) with the decisions of
28 Nov 2026: per-person prices (item 6); deadline and late-change approval set by the admin (item 7); meals on
arrival/departure days set by the admin (D-31); no choice = no food service (D-32); one option per meal (D-33);
food refunded in full on cancellation (item 5).

Seed: breakfast ₹250/₹250/₹300 (departure day only, not arrival), lunch ₹450/₹450/₹350 and dinner ₹450/₹450/₹750
(arrival day, not departure); FOOD tax CGST 2.5% + SGST 2.5%; deadline 24 h before check-in."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.booking_helpers import guest_token, room_ids
from tests.conftest import editable
from tests.pay_helpers import fresh, order_id, pay, scalar, staff_view, start
from tests.test_operations import arrive

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def amt(x) -> Decimal:
    return D(str(x))


def menu(client, stay):
    return client.get("/api/menu", params={"check_in": stay["check_in"], "check_out": stay["check_out"]}).json()


def option(client, stay, day: int, meal: str, name: str) -> dict:
    d = menu(client, stay)["days"][day]
    m = next(m for m in d["meals"] if m["meal_type"] == meal)
    return next(o for o in m["options"] if o["name"] == name)


def sel(stay, day, meal, opt, persons=2, note=None):
    d = date.fromisoformat(stay["check_in"]) + timedelta(days=day)
    return {"service_date": str(d), "meal_type": meal, "menu_option_id": opt["id"], "persons": persons,
            "special_instructions": note}


def hold_with_food(client, stay, food, token=None):
    token = token or guest_token(client)[0]
    r = client.post("/api/holds", json={**stay, "food": food, "full_name": "Food Guest", "accept_terms": True},
                    headers={"X-Guest-Token": token})
    return r, token


def paid_booking(client, stay, food, option_="FULL"):
    r, token = hold_with_food(client, stay, food)
    assert r.status_code == 201, r.text
    ref = r.json()["reference"]
    pay(order_id(start(client, ref, token, option_)))
    return ref, token


def test_d31_a16_30_meals_offered_per_date(client, R):
    """Arrival day: lunch and dinner; middle day: all three; departure day: breakfast only."""
    s = fresh(R, 2)
    days = menu(client, s)["days"]
    assert [d["day_type"] for d in days] == ["ARRIVAL", "STAY", "DEPARTURE"]
    assert [[m["meal_type"] for m in d["meals"]] for d in days] == [["LUNCH", "DINNER"], ["BREAKFAST", "LUNCH", "DINNER"],
                                                                     ["BREAKFAST"]]
    assert [o["name"] for o in days[1]["meals"][0]["options"]] == ["South Indian", "North Indian", "Continental"]


def test_quote_includes_food_per_person_with_food_tax(client, R):
    """Item 6: per person. 2 × ₹450 lunch = ₹900 + 5% food GST."""
    s = fresh(R, 1)
    lunch = option(client, s, 0, "LUNCH", "South Indian Meals")
    q = client.post("/api/quotes", json={**s, "food": [sel(s, 0, "LUNCH", lunch)]}).json()
    food = [ln for ln in q["lines"] if ln["line_type"] == "FOOD"]
    assert len(food) == 1 and amt(food[0]["line_total"]) == D("900") and amt(food[0]["tax_amount"]) == D("45")
    assert food[0]["description"] == "Lunch – South Indian Meals (× 2 persons)"
    assert amt(q["food_total"]) == D("900")


def test_db031_meal_not_served_on_that_day_rejected(client, R):
    s = fresh(R, 1)
    bf = option(client, s, 1, "BREAKFAST", "South Indian")
    r = client.post("/api/quotes", json={**s, "food": [sel(s, 0, "BREAKFAST", bf)]})
    assert r.status_code == 422 and "Breakfast is not served" in r.text


def test_d33_one_option_per_meal_and_persons_limit(client, R):
    s = fresh(R, 1)
    a = option(client, s, 0, "DINNER", "South Indian")
    b = option(client, s, 0, "DINNER", "North Indian")
    split = client.post("/api/quotes", json={**s, "food": [sel(s, 0, "DINNER", a, 1), sel(s, 0, "DINNER", b, 1)]})
    assert split.status_code == 422 and "cannot be split" in split.text
    many = client.post("/api/quotes", json={**s, "food": [sel(s, 0, "DINNER", a, 3)]})
    assert many.status_code == 422 and "more than the 2 guests" in many.text


def test_a16_13_first_booking_with_meals_per_date(client, h, R):
    """A8.3 / A16-13: guest chooses meals for each date during the first booking; kept separately per date."""
    s = fresh(R, 2)
    food = [sel(s, 0, "DINNER", option(client, s, 0, "DINNER", "Special Dinner"), 2, "No onion, no garlic"),
            sel(s, 1, "BREAKFAST", option(client, s, 1, "BREAKFAST", "Continental")),
            sel(s, 2, "BREAKFAST", option(client, s, 2, "BREAKFAST", "South Indian"), 1)]
    ref, token = paid_booking(client, s, food)
    meals = client.get(f"/api/bookings/{ref}/meals", headers={"X-Guest-Token": token}).json()
    chosen = [(d["date"], m["meal_type"], m["selection"]["persons"]) for d in meals["days"] for m in d["meals"] if m["selection"]]
    assert len(chosen) == 3 and meals["open"] is True
    v = staff_view(client, h, ref)
    food_lines = [ln for ln in v["price"]["lines"] if ln["line_type"] == "FOOD"]
    assert sum(amt(ln["line_total"]) for ln in food_lines) == D("1500") + D("600") + D("250")
    other, _ = guest_token(client)
    assert client.get(f"/api/bookings/{ref}/meals", headers={"X-Guest-Token": other}).status_code == 404


def test_a21_kitchen_sheet_shows_confirmed_meals_with_notes(client, h, R):
    s = fresh(R, 1)
    dinner = option(client, s, 0, "DINNER", "North Indian")
    ref, _ = paid_booking(client, s, [sel(s, 0, "DINNER", dinner, 2, "Jain food")])
    pending, _ = hold_with_food(client, fresh(R, 1), [])
    ks = client.get("/api/staff/kitchen-sheet", headers=h["frontdesk1"],
                    params={"start": s["check_in"], "end": s["check_in"]}).json()
    line = next(e for e in ks["lines"] if e["option"] == "North Indian" and e["meal_type"] == "DINNER")
    b = next(x for x in line["bookings"] if x["reference"] == ref)
    assert b["persons"] == 2 and b["instructions"] == "Jain food"
    rep = client.get("/api/reports/kitchen-sheet", headers=h["frontdesk1"],
                     params={"start": s["check_in"], "end": s["check_in"], "format": "csv"})
    assert "Jain food" in rep.text
    assert client.get("/api/staff/kitchen-sheet", headers=h["guest1"],
                      params={"start": s["check_in"], "end": s["check_in"]}).status_code == 403


def test_staff_change_meals_before_deadline_reprices(client, h, R):
    s = fresh(R, 1)
    ref, _ = paid_booking(client, s, [])
    lunch = option(client, s, 0, "LUNCH", "Variety Rice")
    r = client.put(f"/api/staff/bookings/{ref}/meals", headers=h["reservations1"],
                   json={"meals": [sel(s, 0, "LUNCH", lunch)]})
    assert r.status_code == 200, r.text
    assert amt(r.json()["difference"]) == D("740")         # 2 × 350 = 700 + 5% = 735 → rounded total
    v = staff_view(client, h, ref)
    assert v["payment_detail"]["state"] == "ADDITIONAL_DUE"
    assert v["amendments"][-1]["amendment_type"] == "FOOD"


def test_db030_late_change_needs_administrator_and_reason(client, h, R, current_config):
    s = fresh(R, 2)
    ref, _ = paid_booking(client, s, [])
    arrive(ref)                                              # check-in was yesterday: deadline passed
    v = staff_view(client, h, ref)
    stay = {"check_in": v["check_in"], "check_out": v["check_out"]}
    dinner = option(client, stay, 1, "DINNER", "South Indian")
    body = {"meals": [sel(stay, 1, "DINNER", dinner)]}
    r = client.put(f"/api/staff/bookings/{ref}/meals", headers=h["reservations1"], json=body)
    assert r.status_code == 409 and "approved by an Administrator" in r.text
    r = client.put(f"/api/staff/bookings/{ref}/meals", headers=h["admin1"], json=body)
    assert r.status_code == 422 and "reason" in r.text
    r = client.put(f"/api/staff/bookings/{ref}/meals", headers=h["admin1"],
                   json={**body, "late_change_reason": "Guest asked at the desk"})
    assert r.status_code == 200 and r.json()["late"] is True
    assert scalar("SELECT count(*) FROM resort_app.food_selection_overrides o JOIN resort_app.booking_food_selections s "
                  "ON s.id = o.booking_food_selection_id JOIN resort_app.bookings b ON b.id = s.booking_id "
                  "WHERE b.booking_reference = :r", r=ref) == 1
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, food_late_change_allowed=False))
    r = client.put(f"/api/staff/bookings/{ref}/meals", headers=h["admin1"],
                   json={"meals": [], "late_change_reason": "Cancel dinner"})
    assert r.status_code == 409 and "late changes are not allowed" in r.text


def test_a16_14_deadline_is_configuration_and_guest_first_booking_after_deadline(client, R, current_config, h):
    s = fresh(R, 1)
    lunch = option(client, s, 0, "LUNCH", "South Indian Meals")
    before = client.get("/api/menu", params={"check_in": s["check_in"], "check_out": s["check_out"]}).json()["deadline"]
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, food_selection_cutoff_hours=72))
    after = client.get("/api/menu", params={"check_in": s["check_in"], "check_out": s["check_out"]}).json()["deadline"]
    assert before != after
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, food_selection_cutoff_hours=100000))
    r, _ = hold_with_food(client, s, [sel(s, 0, "LUNCH", lunch)])
    assert r.status_code == 422 and "Food choices for these dates have closed" in r.text


def test_a16_11_a16_12_menu_admin_nine_options_and_price_types(client, h, R):
    data = client.get("/api/admin/food", headers=h["admin1"]).json()
    lunch = next(m for m in data["meals"] if m["meal_type"] == "LUNCH")
    ten = client.post("/api/admin/food/options", headers=h["admin1"],
                      json={"meal_id": lunch["id"], "option_number": 10, "option_name": "Tenth"})
    assert ten.status_code == 422                                     # DB-010 via the API
    dup = client.post("/api/admin/food/options", headers=h["admin1"],
                      json={"meal_id": lunch["id"], "option_number": 1, "option_name": "Duplicate number"})
    assert dup.status_code == 409
    o = client.post("/api/admin/food/options", headers=h["admin1"],
                    json={"meal_id": lunch["id"], "option_number": 4, "option_name": "Kids Meal"}).json()
    comp = client.post("/api/admin/food/prices", headers=h["admin1"], json={
        "menu_option_id": o["id"], "pricing_type": "COMPLIMENTARY", "amount": "0", "valid_from": "2026-11-01"})
    assert comp.status_code == 201
    s = fresh(R, 1)
    q = client.post("/api/quotes", json={**s, "food": [{"service_date": s["check_in"], "meal_type": "LUNCH",
                                                        "menu_option_id": o["id"], "persons": 2}]}).json()
    line = next(ln for ln in q["lines"] if ln["line_type"] == "FOOD")
    assert amt(line["line_total"]) == 0 and "complimentary" in line["description"]
    client.post("/api/admin/food/prices", headers=h["admin1"], json={
        "menu_option_id": o["id"], "pricing_type": "FIXED_PACKAGE", "amount": "500", "valid_from": "2026-11-01"})
    q = client.post("/api/quotes", json={**s, "food": [{"service_date": s["check_in"], "meal_type": "LUNCH",
                                                        "menu_option_id": o["id"], "persons": 2}]}).json()
    line = next(ln for ln in q["lines"] if ln["line_type"] == "FOOD")
    assert amt(line["line_total"]) == D("500") and amt(line["quantity"]) == 1
    assert client.post("/api/admin/food/options", headers=h["reservations1"],
                       json={"meal_id": lunch["id"], "option_number": 5, "option_name": "X1"}).status_code == 403


def test_food_price_change_keeps_history_and_booking_snapshot(client, h, R):
    s = fresh(R, 1)
    lunch = option(client, s, 0, "LUNCH", "North Indian Meals")
    ref, _ = paid_booking(client, s, [sel(s, 0, "LUNCH", lunch)])
    r = client.post("/api/admin/food/prices", headers=h["admin1"], json={
        "menu_option_id": lunch["id"], "pricing_type": "PER_PERSON", "amount": "500", "valid_from": s["check_in"]})
    assert r.status_code == 201
    try:
        assert option(client, s, 0, "LUNCH", "North Indian Meals")["amount"] == 500
        earlier = {"check_in": "2027-01-05", "check_out": "2027-01-06"}
        assert option(client, earlier, 0, "LUNCH", "North Indian Meals")["amount"] == 450   # old price kept before
        line = next(ln for ln in staff_view(client, h, ref)["price"]["lines"] if ln["line_type"] == "FOOD")
        assert amt(line["unit_amount"]) == D("450")                                      # booking unchanged
    finally:
        client.post("/api/admin/food/prices", headers=h["admin1"], json={
            "menu_option_id": lunch["id"], "pricing_type": "PER_PERSON", "amount": "450", "valid_from": "2026-11-01"})


def test_item5_food_refunded_in_full_on_cancellation(client, h, R):
    """Tier 3 (50%): 50% of the room (₹2,000 of ₹4,000) + all the food (₹900)."""
    s = fresh(R, 1)
    lunch = option(client, s, 0, "LUNCH", "South Indian Meals")
    ref, _ = paid_booking(client, s, [sel(s, 0, "LUNCH", lunch)])
    shift = scalar("SELECT ((now() AT TIME ZONE 'Asia/Kolkata')::date + 2) - check_in FROM resort_app.bookings WHERE booking_reference = :r", r=ref)
    from tests.pay_helpers import sql
    sql("UPDATE resort_app.booking_price_lines SET service_date = service_date + :s WHERE booking_id = "
        "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", s=shift, r=ref)
    sql("UPDATE resort_app.bookings SET check_in = check_in + :s, check_out = check_out + :s WHERE booking_reference = :r",
        s=shift, r=ref)
    p = client.get(f"/api/staff/bookings/{ref}/cancellation-preview", headers=h["reservations1"]).json()
    room = amt(p["stay_charges_before_tax"])
    assert p["tier"]["tier"] == 3 and amt(p["food"]) == D("900")
    assert amt(p["refund"]) == room / 2 + D("900")


def test_date_change_clears_meals_for_old_dates(client, h, R):
    s = fresh(R, 1)
    lunch = option(client, s, 0, "LUNCH", "South Indian Meals")
    ref, _ = paid_booking(client, s, [sel(s, 0, "LUNCH", lunch)])
    new = fresh(R, 1)
    while new["room_ids"] != s["room_ids"]:
        new = fresh(R, 1)
    q = client.post(f"/api/admin/bookings/{ref}/date-change-quote", headers=h["admin1"],
                    json={"check_in": new["check_in"], "check_out": new["check_out"]}).json()
    assert amt(q["food_removed"]) == D("945")
    r = client.post(f"/api/admin/bookings/{ref}/date-change", headers=h["admin1"],
                    json={"check_in": new["check_in"], "check_out": new["check_out"], "policy_accepted": True})
    assert r.status_code == 200, r.text
    v = staff_view(client, h, ref)
    assert not any(ln["line_type"] == "FOOD" for ln in v["price"]["lines"])
    meals = client.get(f"/api/staff/bookings/{ref}/meals", headers=h["reservations1"]).json()
    assert not any(m["selection"] for d in meals["days"] for m in d["meals"])


def test_invoice_food_line_uses_restaurant_sac(client, h, R):
    s = fresh(R, 1)
    dinner = option(client, s, 0, "DINNER", "South Indian")
    ref, _ = paid_booking(client, s, [sel(s, 0, "DINNER", dinner)])
    from tests.pay_helpers import end_stay
    end_stay(ref)
    inv = client.post(f"/api/staff/bookings/{ref}/invoice", headers=h["frontdesk1"]).json()
    food = next(ln for ln in inv["details"]["lines"] if "Dinner" in ln["description"])
    assert food["sac"] == "996331"
