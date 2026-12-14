"""Pricing engine: rates, special dates, extra guests, taxes, rounding, price-list history
(A9, A9.2, A9.3, A10, A16-15, A16-19, B6.12.6, B6.12.6a, DB-012, DB-023, DB-058).

Seed TEST DATA (app/seed.py): room weekday 4,000 / weekend 5,000 / festival 6,500 (min 2 nights);
whole resort 11,000 / 14,000 / 18,000; extra adult 750, extra child 350 per night; children
aged 5 or under free; GST 2.5% + 2.5% up to 7,500 per room-night, 9% + 9% above; total
rounded to the nearest 10."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.seed import FESTIVAL
from app.services.pricing import round_total
from tests.booking_helpers import FRI, SAT, TUE, hold, night, room_ids, stay
from tests.conftest import editable

D = Decimal


def amt(x) -> Decimal:
    return D(str(x))


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def quote(client, body):
    r = client.post("/api/quotes", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_weekday_and_weekend_rates(client, R):
    wd = quote(client, stay(night(TUE, 30), rooms=[R["R1"]]))
    we = quote(client, stay(night(FRI, 30), rooms=[R["R1"]]))
    sat = quote(client, stay(night(SAT, 30), rooms=[R["R1"]]))
    assert [amt(q["subtotal"]) for q in (wd, we, sat)] == [D("4000"), D("5000"), D("5000")]
    assert "weekday rate" in wd["lines"][0]["description"] and "weekend rate" in we["lines"][0]["description"]


def test_itemised_breakdown_and_validity(client, R):
    """A9.2: nightly rates, extra guests, taxes, total, pay-now, non-refundable, balance, valid-until."""
    q = quote(client, stay(night(TUE, 31), rooms=[R["R1"]], adults=2, child_ages=[8, 4]))
    assert [ln["line_type"] for ln in q["lines"]] == ["ROOM_NIGHT", "EXTRA_CHILD"]
    assert amt(q["subtotal"]) == D("4350") and amt(q["tax_total"]) == D("217.5")
    assert amt(q["total_before_rounding"]) == D("4567.5")
    assert amt(q["total"]) == D("4570") and amt(q["rounding_adjustment"]) == D("2.5")
    assert {t["tax_name"] for t in q["tax_summary"]} == {"CGST", "SGST"}
    assert amt(q["payment_options"]["ADVANCE"]["pay_now"]) == D("1000")
    assert amt(q["payment_options"]["ADVANCE"]["balance"]) == D("3570")
    assert amt(q["non_refundable_amount"]) == D("1000")
    assert q["balance_note"] is None and q["balance_due_at"]            # item 3 decided: deadline set
    valid = datetime.fromisoformat(q["valid_until"]) - datetime.fromisoformat(q["quoted_at"])
    assert valid == timedelta(minutes=30)
    assert q["guests"]["free_children"] == 1                         # age 4 <= free-child age 5


def test_extra_adults_above_standard_occupancy(client, R):
    """Item 9: 4 adults in a room with standard occupancy 2 -> 2 extra adults x 750."""
    q = quote(client, stay(night(TUE, 32), rooms=[R["R1"]], adults=4))
    assert q["occupancy"] == {"standard_guest_count": 2, "extra_adults": 2, "extra_children": 0, "extra_beds": 2}
    extra = next(ln for ln in q["lines"] if ln["line_type"] == "EXTRA_ADULT")
    assert amt(extra["quantity"]) == 2 and amt(extra["line_total"]) == D("1500")
    assert amt(q["total"]) == D("5780")                               # 5,775.00 rounded half up


def test_children_count_in_standard_setting(client, h, R, current_config):
    """Admin setting: whether children use the standard places."""
    body = stay(night(TUE, 33), rooms=[R["R1"]], adults=1, child_ages=[8])
    assert amt(quote(client, body)["subtotal"]) == D("4000")           # child fills the 2nd standard place
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, children_count_in_standard=False))
    assert amt(quote(client, body)["subtotal"]) == D("4350")           # child is always charged


def test_free_child_age_setting(client, h, R, current_config):
    body = stay(night(TUE, 34), rooms=[R["R1"]], adults=2, child_ages=[5, 6])
    assert amt(quote(client, body)["subtotal"]) == D("4350")           # only the 6-year-old pays
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, free_child_max_age=None))
    assert amt(quote(client, body)["subtotal"]) == D("4700")


def test_whole_resort_package_rate(client, R):
    """Rooms booked together use the whole-resort package rate when one is set."""
    ci = night(TUE, 35)
    whole = quote(client, stay(ci, rooms=[], whole=True, adults=6))
    assert whole["whole_resort"] is True and whole["lines"][0]["line_type"] == "WHOLE_RESORT_NIGHT"
    assert amt(whole["subtotal"]) == D("11000") and amt(whole["total"]) == D("11550")
    all3 = quote(client, stay(ci, rooms=[R["R1"], R["R2"], R["R3"]], adults=6))
    assert all3["whole_resort"] is True and amt(all3["subtotal"]) == D("11000")
    two = quote(client, stay(ci, rooms=[R["R1"], R["R2"]], adults=4))
    assert two["whole_resort"] is False and amt(two["subtotal"]) == D("8000")


def test_whole_resort_standard_occupancy_is_admin_set(client, h, R, current_config):
    body = stay(night(TUE, 36), rooms=[], whole=True, adults=8)
    assert quote(client, body)["occupancy"]["standard_guest_count"] == 6    # blank = sum of rooms
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, standard_guest_count=8))
    q = quote(client, body)
    assert q["occupancy"]["standard_guest_count"] == 8 and amt(q["subtotal"]) == D("11000")


def test_festival_rate_minimum_nights_and_higher_tax_band(client, R):
    """Special-date rate with a 2-night minimum; value above 7,500 per room-night -> 18% GST band."""
    start = FESTIVAL[2] + timedelta(days=4)  # inside the festival period
    if start <= date.today() + timedelta(days=1):
        pytest.skip("festival period already passed")
    one = client.post("/api/quotes", json=stay(start, nights=1, rooms=[R["R3"]], adults=2))
    assert one.status_code == 422 and "minimum stay of 2 nights" in one.text
    q = quote(client, stay(start, nights=2, rooms=[R["R3"]], adults=4))
    assert "Christmas & New Year rate" in q["lines"][0]["description"]
    assert all(amt(n["per_room_value"]) == D("8000") for n in q["nightly"])     # 6,500 + 2 x 750
    assert {(t["tax_name"], amt(t["rate"])) for t in q["tax_summary"]} == {("CGST", D("9")), ("SGST", D("9"))}
    assert amt(q["total"]) == D("18880")                                         # 16,000 x 1.18


def test_rounding_rule_values():
    """D-28 decided: nearest 10, half up."""
    assert round_total(D("4567.50"), "NEAREST_10") == D("4570")
    assert round_total(D("4564.99"), "NEAREST_10") == D("4560")
    assert round_total(D("4565.00"), "NEAREST_10") == D("4570")
    assert round_total(D("4565.40"), "NEAREST_1") == D("4565")
    with pytest.raises(Exception):
        round_total(D("1"), None)


def test_rounding_rule_is_configuration(client, h, R, current_config):
    body = stay(night(TUE, 37), rooms=[R["R1"]], adults=2, child_ages=[8, 4])
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, rounding_rule="NONE"))
    assert amt(quote(client, body)["total"]) == D("4567.5")
    r = client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
                   json=editable(current_config, rounding_rule="NEAREST_100"))
    assert r.status_code == 422


def _current_rule(client, h, room_id, rule_type):
    rules = client.get("/api/admin/history/pricing_rules", headers=h["admin1"]).json()
    return next(r for r in rules if r["room_id"] == room_id and r["rule_type"] == rule_type
                and r["superseded_at"] is None)


def _rule_body(rule, **changes):
    keys = ["rule_name", "rule_type", "priority", "valid_from", "valid_to", "day_of_week", "nightly_rate",
            "special_date_id", "min_nights", "room_id"]
    return {**{k: rule[k] for k in keys}, **changes}


def test_db012_db058_rate_edit_keeps_history_and_booking_snapshot(client, h, R):
    """DB-058: editing a rate supersedes the old row; the price list as of yesterday is unchanged.
    DB-012 / A16-19: an existing booking keeps its price lines."""
    ci = night(TUE, 38)
    booking = hold(client, stay(ci, rooms=[R["R2"]])).json()
    old = _current_rule(client, h, R["R2"], "WEEKDAY")
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    try:
        r = client.put(f"/api/admin/pricing-rules/{old['id']}", headers=h["admin1"],
                       json=_rule_body(old, nightly_rate="4400"))
        assert r.status_code == 200, r.text
        new = r.json()
        assert new["supersedes_id"] == old["id"] and amt(new["nightly_rate"]) == D("4400")
        hist = {x["id"]: x for x in client.get("/api/admin/history/pricing_rules", headers=h["admin1"]).json()}
        assert hist[old["id"]]["superseded_at"] is not None and amt(hist[old["id"]]["nightly_rate"]) == D("4000")
        assert amt(quote(client, stay(ci + timedelta(days=7), rooms=[R["R2"]]))["subtotal"]) == D("4400")
        pl_then = client.get("/api/admin/price-list", headers=h["admin1"],
                             params={"start": str(ci), "days": 1, "as_of": yesterday}).json()
        assert amt(pl_then["nights"][0]["rooms"][str(R["R2"])]["rate"]) == D("4000")
        pl_now = client.get(f"/api/admin/price-list?start={ci}&days=1", headers=h["admin1"]).json()
        assert amt(pl_now["nights"][0]["rooms"][str(R["R2"])]["rate"]) == D("4400")
        again = client.get(f"/api/staff/bookings/{booking['reference']}", headers=h["reservations1"]).json()
        assert amt(again["price"]["lines"][0]["unit_amount"]) == D("4000")
        assert amt(again["price"]["total"]) == D("4200")
    finally:
        cur = _current_rule(client, h, R["R2"], "WEEKDAY")
        client.put(f"/api/admin/pricing-rules/{cur['id']}", headers=h["admin1"],
                   json=_rule_body(cur, nightly_rate="4000"))


def test_db023_equal_priority_rules_rejected(client, h, R):
    """DB-023: two rules with the same priority that can apply to the same night are rejected."""
    body = {"rule_name": "Clash test", "rule_type": "WEEKEND", "priority": 20, "valid_from": "2027-03-01",
            "nightly_rate": "5200", "room_id": R["R1"]}
    r = client.post("/api/admin/pricing-rules", headers=h["admin1"], json=body)
    assert r.status_code == 409 and "same priority" in r.json()["detail"]["message"]
    weekday_only = {**body, "rule_type": "DATE_OVERRIDE", "priority": 10, "valid_from": "2027-03-06",
                    "valid_to": "2027-03-06"}            # a Saturday: weekday rule (prio 10) does not apply
    r2 = client.post("/api/admin/pricing-rules", headers=h["admin1"], json=weekday_only)
    assert r2.status_code == 201, r2.text
    other_room = {**body, "priority": 20, "room_id": R["R2"], "rule_type": "DATE_OVERRIDE",
                  "valid_from": "2027-03-05", "valid_to": "2027-03-05"}       # Friday, weekend prio 20
    assert client.post("/api/admin/pricing-rules", headers=h["admin1"], json=other_room).status_code == 409
    assert client.delete(f"/api/admin/pricing-rules/{r2.json()['id']}", headers=h["admin1"]).status_code == 200


def test_date_override_takes_precedence(client, h, R):
    ci = night(TUE, 39)
    r = client.post("/api/admin/pricing-rules", headers=h["admin1"], json={
        "rule_name": "Owner event surcharge", "rule_type": "DATE_OVERRIDE", "priority": 90,
        "valid_from": str(ci), "valid_to": str(ci), "nightly_rate": "7000", "room_id": R["R3"]})
    assert r.status_code == 201
    try:
        q = quote(client, stay(ci, rooms=[R["R3"]]))
        assert amt(q["subtotal"]) == D("7000") and q["lines"][0]["description"].endswith("Owner event surcharge")
    finally:
        client.delete(f"/api/admin/pricing-rules/{r.json()['id']}", headers=h["admin1"])
    assert amt(quote(client, stay(ci, rooms=[R["R3"]]))["subtotal"]) == D("4000")


def test_special_date_edit_is_versioned_and_rules_follow(client, h, R):
    """A special date edit creates a new version; rules still find it (lineage)."""
    sd = client.post("/api/admin/special-dates", headers=h["admin1"], json={
        "date_type": "LONG_WEEKEND", "label": "Test long weekend", "start_date": str(night(TUE, 40)),
        "end_date": str(night(TUE, 40))}).json()
    rule = client.post("/api/admin/pricing-rules", headers=h["admin1"], json={
        "rule_name": "Long weekend", "rule_type": "SPECIAL_DATE", "priority": 40, "valid_from": "2026-11-01",
        "nightly_rate": "5500", "special_date_id": sd["id"], "room_id": R["R1"]}).json()
    moved = night(TUE, 41)
    sd2 = client.put(f"/api/admin/special-dates/{sd['id']}", headers=h["admin1"], json={
        "date_type": "LONG_WEEKEND", "label": "Test long weekend", "start_date": str(moved),
        "end_date": str(moved)}).json()
    assert sd2["supersedes_id"] == sd["id"]
    assert amt(quote(client, stay(night(TUE, 40), rooms=[R["R1"]]))["subtotal"]) == D("4000")
    assert amt(quote(client, stay(moved, rooms=[R["R1"]]))["subtotal"]) == D("5500")
    client.delete(f"/api/admin/pricing-rules/{rule['id']}", headers=h["admin1"])
    client.delete(f"/api/admin/special-dates/{sd2['id']}", headers=h["admin1"])


def test_extra_guest_charge_edit_is_versioned(client, h, R):
    rules = client.get("/api/admin/history/guest_charge_rules", headers=h["admin1"]).json()
    adult = next(r for r in rules if r["guest_type"] == "ADULT" and r["superseded_at"] is None)
    body = {k: adult[k] for k in ("rule_name", "guest_type", "included_guest_count", "valid_from", "valid_to")}
    r = client.put(f"/api/admin/guest-charges/{adult['id']}", headers=h["admin1"],
                   json={**body, "charge_per_guest": "900"})
    assert r.status_code == 200 and r.json()["supersedes_id"] == adult["id"]
    try:
        q = quote(client, stay(night(TUE, 42), rooms=[R["R1"]], adults=3))
        assert amt(next(ln for ln in q["lines"] if ln["line_type"] == "EXTRA_ADULT")["line_total"]) == D("900")
        dup = client.post("/api/admin/guest-charges", headers=h["admin1"], json={**body, "charge_per_guest": "1"})
        assert dup.status_code == 409
    finally:
        client.put(f"/api/admin/guest-charges/{r.json()['id']}", headers=h["admin1"],
                   json={**body, "charge_per_guest": "750"})


def test_tax_is_exclusive_and_rates_change_by_new_rule(client, h, R):
    """Item 8 decided: tax added on top; admin-set rate. A rate change = end the old rule, add a new one."""
    incl = client.post("/api/admin/tax-rules", headers=h["admin1"], json={
        "tax_name": "VAT", "tax_rate": "5", "calculation_mode": "INCLUSIVE", "applies_to": "ALL",
        "valid_from": "2027-01-01"})
    assert incl.status_code == 422 and "added on top" in incl.text
    dup = client.post("/api/admin/tax-rules", headers=h["admin1"], json={
        "tax_name": "CGST", "tax_rate": "3", "applies_to": "ACCOMMODATION", "valid_from": "2027-06-01",
        "taxable_value_min": "0", "taxable_value_max": "7500"})
    assert dup.status_code == 409
    cgst = next(t for t in client.get("/api/admin/tax-rules", headers=h["admin1"]).json()
                if t["tax_name"] == "CGST" and amt(t["tax_rate"]) == D("2.5"))
    change_day = night(TUE, 43)
    try:
        end = client.post(f"/api/admin/tax-rules/{cgst['id']}/end", headers=h["admin1"],
                          json={"valid_to": str(change_day - timedelta(days=1))})
        assert end.status_code == 200
        new = client.post("/api/admin/tax-rules", headers=h["admin1"], json={
            "tax_name": "CGST", "tax_rate": "3", "applies_to": "ALL", "valid_from": str(change_day),
            "taxable_value_min": "0", "taxable_value_max": "7500", "sac_code": "996311"})
        assert new.status_code == 201, new.text
        before = quote(client, stay(change_day - timedelta(days=7), rooms=[R["R1"]]))
        after = quote(client, stay(change_day, rooms=[R["R1"]]))
        assert amt(before["tax_total"]) == D("200") and amt(after["tax_total"]) == D("220")
    finally:
        rows = client.get("/api/admin/tax-rules", headers=h["admin1"]).json()
        for t in rows:
            if t["tax_name"] == "CGST" and amt(t["tax_rate"]) == D("3") and t["is_active"]:
                client.post(f"/api/admin/tax-rules/{t['id']}/end", headers=h["admin1"], json={"deactivate": True})
        from sqlalchemy import create_engine, text
        from app.config import settings
        with create_engine(settings.migration_database_url).begin() as c:
            c.execute(text("UPDATE resort_app.tax_rules SET valid_to = NULL WHERE id = :i"), {"i": cgst["id"]})


def test_missing_rate_is_reported_not_guessed(client, h, R):
    """No hard-coded prices: a room with no matching rule cannot be quoted."""
    room = client.post("/api/admin/rooms", headers=h["admin1"], json={
        "room_code": "T9", "room_name": "Test cottage", "max_guests": 2, "standard_guest_count": 2,
        "sort_order": 9, "is_active": True}).json()
    try:
        r = client.post("/api/quotes", json=stay(night(TUE, 44), rooms=[room["id"]]))
        assert r.status_code == 422 and "No rate is set for Test cottage" in r.text
    finally:
        client.put(f"/api/admin/rooms/{room['id']}", headers=h["admin1"], json={
            "room_code": "T9", "room_name": "Test cottage", "max_guests": 2, "standard_guest_count": 2,
            "sort_order": 9, "is_active": False})


def test_pricing_admin_is_administrator_only(client, h, R):
    """A2.1: configuring prices is Administrator only."""
    for who in ("reservations1", "frontdesk1", "accounts1", "guest1"):
        assert client.get("/api/admin/price-list?start=2027-02-01", headers=h[who]).status_code == 403
        assert client.post("/api/admin/pricing-rules", headers=h[who], json={}).status_code == 403
    room_edit = client.put(f"/api/admin/rooms/{R['R1']}", headers=h["reservations1"], json={})
    assert room_edit.status_code == 403


def test_room_settings_validated_and_audited(client, h, R):
    rooms = client.get("/api/admin/rooms", headers=h["admin1"]).json()
    r1 = next(r for r in rooms if r["id"] == R["R1"])
    body = {k: r1[k] for k in ("room_code", "room_name", "max_guests", "standard_guest_count", "sort_order",
                               "is_active")}
    bad = client.put(f"/api/admin/rooms/{R['R1']}", headers=h["admin1"], json={**body, "standard_guest_count": 5})
    assert bad.status_code == 422
    ok = client.put(f"/api/admin/rooms/{R['R1']}", headers=h["admin1"], json={**body, "room_name": "Room 1 – Garden"})
    assert ok.status_code == 200
    item = client.get("/api/admin/audit-logs?entity_name=rooms", headers=h["admin1"]).json()["items"][0]
    assert item["before"] == {"room_name": "Room 1"} and item["after"] == {"room_name": "Room 1 – Garden"}
    client.put(f"/api/admin/rooms/{R['R1']}", headers=h["admin1"], json=body)
