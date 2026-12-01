"""Configuration admin, occupancy, ages, house rules and audit (A2, A4, A5.11, A5.12, A13, A16)."""
from datetime import date, timedelta
from decimal import Decimal

from app.services.terms_service import fmt_inr, render
from tests.conftest import editable


def test_a16_1_admin_changes_max_occupancy_without_code_change(client, h, current_config):
    """A16-1 / DB-008: admin raises then lowers occupancy; validation follows the new value at once."""
    cid = current_config["id"]
    ages = [30] * 13
    r = client.post("/api/occupancy/check", json={"guest_ages": ages}, headers=h["reservations1"]).json()
    assert r["valid"] is False and "exceeds the maximum of 12" in r["violations"][0]

    put = client.put(f"/api/admin/configuration/{cid}",
                     json=editable(current_config, max_total_guests=14, max_adults=14), headers=h["admin1"])
    assert put.status_code == 200 and put.json()["max_total_guests"] == 14
    r = client.post("/api/occupancy/check", json={"guest_ages": ages}, headers=h["reservations1"]).json()
    assert r["valid"] is True and r["limits"]["max_total_guests"] == 14


def test_configuration_change_is_audited_with_before_and_after(client, h, current_config):
    """A13: who changed a value, when, previous and new values."""
    cid = current_config["id"]
    client.put(f"/api/admin/configuration/{cid}", json=editable(current_config, advance_amount=1500),
               headers=h["admin1"])
    item = client.get("/api/admin/audit-logs?entity_name=resort_configuration",
                      headers=h["admin1"]).json()["items"][0]
    assert item["action"] == "UPDATE" and item["actor"] == "Asha Admin"
    assert Decimal(str(item["before"]["advance_amount"])) == Decimal("1000")
    assert Decimal(str(item["after"]["advance_amount"])) == Decimal("1500")
    assert list(item["after"]) == ["advance_amount"]
    assert item["correlation_id"]


def test_db062_ages_12_and_13(client, h):
    """DB-062 / A16-29c: age 12 is a child, age 13 is an adult."""
    r = client.post("/api/occupancy/check", json={"guest_ages": [12, 13]}, headers=h["frontdesk1"]).json()
    assert [g["guest_type"] for g in r["guests"]] == ["CHILD", "ADULT"]
    assert (r["adult_count"], r["child_count"]) == (1, 1)


def test_db063_child_age_limit_is_configuration(client, h, current_config):
    """DB-063: admin changes child_max_age to 10 -> an 11-year-old is an adult."""
    cid = current_config["id"]
    before = client.post("/api/occupancy/check", json={"guest_ages": [11]}, headers=h["admin1"]).json()
    assert before["guests"][0]["guest_type"] == "CHILD"
    client.put(f"/api/admin/configuration/{cid}", json=editable(current_config, child_max_age=10),
               headers=h["admin1"])
    after = client.post("/api/occupancy/check", json={"guest_ages": [11]}, headers=h["admin1"]).json()
    assert after["guests"][0]["guest_type"] == "ADULT" and after["child_max_age"] == 10


def test_adult_and_child_limits(client, h):
    r = client.post("/api/occupancy/check", json={"guest_ages": [5] * 7 + [40]}, headers=h["admin1"]).json()
    assert r["valid"] is False and any("Children 7 exceeds the maximum of 6" in v for v in r["violations"])


def test_db038_link_validity_rejected_by_api(client, h, current_config):
    """DB-038: admin sets link validity to 14 or 1441 minutes -> rejected; 15 and 1440 accepted."""
    cid = current_config["id"]
    for bad in (14, 1441):
        r = client.put(f"/api/admin/configuration/{cid}",
                       json=editable(current_config, payment_link_validity_minutes=bad), headers=h["admin1"])
        assert r.status_code == 422
    for good in (15, 1440):
        r = client.put(f"/api/admin/configuration/{cid}",
                       json=editable(current_config, payment_link_validity_minutes=good), headers=h["admin1"])
        assert r.status_code == 200


def test_stay_rule_validation(client, h, current_config):
    cid = current_config["id"]
    r = client.put(f"/api/admin/configuration/{cid}", json=editable(current_config, min_nights=3, max_nights=2),
                   headers=h["admin1"])
    assert r.status_code == 422 and "Maximum nights" in r.text


def test_db034_effective_dated_versions_and_overlap(client, h, current_config, migrator_engine):
    """DB-034: a new version auto-closes the previous period; an overlapping period is rejected (409)."""
    from sqlalchemy import text
    values = editable(current_config, max_total_guests=10, max_adults=10)
    start = date(2027, 4, 1)
    try:
        r = client.post("/api/admin/configuration", headers=h["admin1"],
                        json={"effective_from": str(start), "values": values})
        assert r.status_code == 201, r.text
        versions = client.get("/api/admin/configuration", headers=h["admin1"]).json()["versions"]
        prev = next(v for v in versions if v["id"] == current_config["id"])
        assert prev["effective_to"] == str(start - timedelta(days=1))
        r2 = client.post("/api/admin/configuration", headers=h["admin1"],
                         json={"effective_from": "2027-05-01", "close_previous": False, "values": values})
        assert r2.status_code == 409 and "overlaps" in r2.text
    finally:
        with migrator_engine.begin() as c:
            c.execute(text("DELETE FROM resort_app.resort_configuration WHERE effective_from >= :d"), {"d": start})
            c.execute(text("UPDATE resort_app.resort_configuration SET effective_to = NULL WHERE id = :i"),
                      {"i": current_config["id"]})


def test_house_rules_render_from_configuration(client, h):
    """A16-29b: all placeholders are filled from configuration."""
    r = client.get("/api/terms/current/HOUSE_RULES", headers=h["guest1"])
    assert r.status_code == 200
    text = r.json()["rendered"]
    assert "{{" not in text
    for expected in ("Welcome to Lakshmi Resort!", "From 12:00 PM", "By 11:00 AM", "between 9:00 AM and 8:00 PM",
                     "from 10:00 PM to 7:00 AM", "Pool Hours: 7:00 AM – 8:00 PM", "Children under 12",
                     "A cleaning fee of ₹3,000", "permitted only inside private rooms",
                     "Pets are not permitted on the resort premises."):
        assert expected in text, expected


def test_db064_house_rules_cannot_publish_with_empty_placeholder(client, h, current_config):
    """DB-064: house rules with pool hours not configured -> rejected, and not shown to guests."""
    cid = current_config["id"]
    client.put(f"/api/admin/configuration/{cid}",
               json=editable(current_config, pool_hours_start=None, pool_hours_end=None), headers=h["admin1"])
    template = client.get("/api/admin/terms?document_type=HOUSE_RULES", headers=h["admin1"]).json()["versions"][0]
    r = client.post("/api/admin/terms", headers=h["admin1"], json={
        "document_type": "HOUSE_RULES", "version_label": "v-test-missing",
        "content": template["content"], "effective_from": "2026-11-28T00:00:00Z"})
    assert r.status_code == 422
    assert set(r.json()["detail"]["missing"]) == {"pool_hours_start", "pool_hours_end"}
    shown = client.get("/api/terms/current/HOUSE_RULES", headers=h["guest1"])
    assert shown.status_code == 409


def test_unknown_placeholder_rejected(client, h):
    r = client.post("/api/admin/terms/preview", headers=h["admin1"], json={"content": "Hi {{wifi_password}}"})
    assert r.json()["unknown"] == ["wifi_password"] and r.json()["publishable"] is False


def test_terms_publish_is_admin_only(client, h):
    body = {"document_type": "TERMS", "version_label": "v-x", "content": "x", "effective_from": "2027-01-01T00:00:00Z"}
    assert client.post("/api/admin/terms", json=body, headers=h["reservations1"]).status_code == 403


def test_render_and_inr_formatting_units():
    assert fmt_inr(Decimal("3000")) == "₹3,000"
    assert fmt_inr(Decimal("125000")) == "₹1,25,000"
    assert fmt_inr(Decimal("1234567.5")) == "₹12,34,567.50"
    out = render("{{a}} and {{b}}", {"a": "x", "b": None})
    assert out["missing"] == ["b"] and out["rendered"] == "x and {{b}}"


def test_business_date_uses_resort_timezone(client, h):
    """A19 / B2.1: 'today' (and the configuration in effect) is the resort's local date, not UTC."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ov = client.get("/api/staff/overview", headers=h["frontdesk1"]).json()
    assert ov["today"] == str(datetime.now(ZoneInfo("Asia/Kolkata")).date())


def test_resort_timezone_must_be_iana(client, h):
    r = client.put("/api/admin/resort", json={"name": "Lakshmi Resort", "timezone": "IST"}, headers=h["admin1"])
    assert r.status_code == 422


def test_brand_colour_admin_sets_everyone_reads(client, h):
    # Anyone (even signed out: login and guest booking pages) can read the colour.
    assert client.get("/api/branding").json()["brand_color"] == "#1d5c55"
    # Only the administrator may change it.
    assert client.put("/api/admin/branding", json={"brand_color": "#123456"}, headers=h["frontdesk1"]).status_code == 403
    assert client.put("/api/admin/branding", json={"brand_color": "#123456"}).status_code == 401
    for bad in ("123456", "#12345", "#12345g", "red"):
        assert client.put("/api/admin/branding", json={"brand_color": bad}, headers=h["admin1"]).status_code == 422
    r = client.put("/api/admin/branding", json={"brand_color": "#A4372A"}, headers=h["admin1"])
    assert r.status_code == 200 and r.json()["brand_color"] == "#a4372a"
    assert client.get("/api/branding").json()["brand_color"] == "#a4372a"
    audit = client.get("/api/admin/audit-logs", params={"entity_name": "resorts"}, headers=h["admin1"]).json()
    assert any((a["after"] or {}).get("brand_color") == "#a4372a" for a in audit["items"])
    client.put("/api/admin/branding", json={"brand_color": "#1d5c55"}, headers=h["admin1"])
