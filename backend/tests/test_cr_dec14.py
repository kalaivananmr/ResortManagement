"""Change request of 14 Dec 2026 (release 1.8.0):
* children are charged by age band (free bands, a charge per night for the others);
* guests above the standard occupancy pay for an extra bed (adults, and children of a chargeable age);
* GST can be added or removed in one step;
* the name a WhatsApp booking is made in can be changed (by the guest with NAME ..., or by staff)."""
from __future__ import annotations

from decimal import Decimal

import pytest

from tests.booking_helpers import new_mobile
from tests.pay_helpers import fresh, fresh_whole, scalar
from tests.test_operations import R  # noqa: F401 - R is a fixture
from tests.test_whatsapp import conv, replies, wa

D = Decimal


@pytest.fixture
def bands(client, h):
    """Child age bands: 0-4 free, 5-9 ₹300, 10-12 ₹500 (child maximum age 12). Removed afterwards."""
    made = []
    for a, b, c in ((0, 4, "0"), (5, 9, "300"), (10, 12, "500")):
        r = client.post("/api/admin/child-age-charges", headers=h["admin1"],
                        json={"age_from": a, "age_to": b, "charge_per_night": c})
        assert r.status_code == 201, r.text
        made.append(r.json())
    yield made
    for b in client.get("/api/admin/child-age-charges", headers=h["admin1"]).json()["bands"]:
        assert client.delete(f"/api/admin/child-age-charges/{b['id']}", headers=h["admin1"]).status_code == 200


def _quote(client, body):
    r = client.post("/api/quotes", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _extra(client, s, adults, ages):
    """What the guests above the standard cost, against the same stay with 2 adults (the room's standard)."""
    base = _quote(client, {**s, "adults": 2, "child_ages": []})
    q = _quote(client, {**s, "adults": adults, "child_ages": ages})
    return D(str(q["subtotal"])) - D(str(base["subtotal"])), q


def test_children_pay_by_age_band_as_an_extra_bed(client, bands, R):
    s = fresh(R)
    extra, q = _extra(client, s, 2, [7, 11])           # the standard (2) is full: both children need beds
    assert extra == D("800")
    kids = [ln for ln in q["lines"] if ln["line_type"] == "EXTRA_CHILD"]
    assert sorted(ln["description"] for ln in kids) == [
        "Extra bed – child (age 10–12) × 1 above standard occupancy of 2",
        "Extra bed – child (age 5–9) × 1 above standard occupancy of 2"]
    assert q["occupancy"]["extra_beds"] == 2 and q["occupancy"]["extra_children"] == 2


def test_a_free_standard_place_goes_to_the_child_charged_most(client, bands, R):
    s = fresh(R)
    extra, q = _extra(client, s, 1, [3, 7, 11])        # one standard place left: the 11-year-old (₹500) takes it
    assert extra == D("300")
    assert q["guests"]["free_children"] == 1                          # the 3-year-old (band 0-4, free)
    assert [ln["description"] for ln in q["lines"] if ln["line_type"] == "EXTRA_CHILD"] == [
        "Extra bed – child (age 5–9) × 1 above standard occupancy of 2"]


def test_above_child_age_is_an_adult_extra_bed(client, bands, R):
    s = fresh(R)
    extra, q = _extra(client, s, 2, [13])
    assert extra == D("750")                                          # the adult extra-bed charge (seed)
    assert [ln["description"] for ln in q["lines"] if ln["line_type"] == "EXTRA_ADULT"] == [
        "Extra bed – adult × 1 above standard occupancy of 2"]


def test_without_bands_the_free_age_and_child_charge_apply(client, R):
    s = fresh(R)
    extra, _ = _extra(client, s, 2, [4, 8])            # free up to 5, then the CHILD charge (₹350)
    assert extra == D("350")


def test_band_rules(client, h, bands):
    r = client.post("/api/admin/child-age-charges", headers=h["admin1"],
                    json={"age_from": 13, "age_to": 15, "charge_per_night": "200"})
    assert r.status_code == 422 and "adults" in r.text
    r = client.post("/api/admin/child-age-charges", headers=h["admin1"],
                    json={"age_from": 4, "age_to": 6, "charge_per_night": "200"})
    assert r.status_code == 409
    mid = next(b for b in bands if b["age_from"] == 5)
    r = client.put(f"/api/admin/child-age-charges/{mid['id']}", headers=h["admin1"],
                   json={"age_from": 5, "age_to": 9, "charge_per_night": "250", "label": "Age 5 to 9"})
    assert r.status_code == 200 and r.json()["supersedes_id"] == mid["id"]
    listed = client.get("/api/admin/child-age-charges", headers=h["admin1"]).json()["bands"]
    assert [(b["age_from"], D(str(b["charge_per_night"])), b["free"]) for b in listed] == [
        (0, D("0"), True), (5, D("250"), False), (10, D("500"), False)]
    hist = client.get("/api/admin/history/child_age_charges", headers=h["admin1"]).json()
    assert any(x["id"] == mid["id"] and x["superseded_at"] for x in hist)
    assert client.post("/api/admin/child-age-charges", headers=h["frontdesk1"],
                       json={"age_from": 0, "age_to": 1, "charge_per_night": "0"}).status_code == 403


def test_gst_can_be_removed_and_added(client, h, current_config, R):
    s = fresh(R)
    assert D(str(_quote(client, s)["tax_total"])) > 0
    r = client.put("/api/admin/gst", headers=h["admin1"], json={"gst_enabled": False})
    assert r.status_code == 200 and r.json()["gst_enabled"] is False
    assert client.get("/api/admin/gst", headers=h["admin1"]).json()["gst_enabled"] is False
    q = _quote(client, s)
    assert D(str(q["tax_total"])) == 0 and q["tax_summary"] == []
    assert client.put("/api/admin/gst", headers=h["frontdesk1"], json={"gst_enabled": True}).status_code == 403
    assert client.put("/api/admin/gst", headers=h["admin1"], json={"gst_enabled": True}).json()["gst_enabled"]
    assert D(str(_quote(client, s)["tax_total"])) > 0


def test_chatbot_quote_without_gst_does_not_mention_gst(client, h, current_config, R):
    client.put("/api/admin/gst", headers=h["admin1"], json={"gst_enabled": False})
    s = fresh_whole(1)
    mob = new_mobile()
    wa(client, mob, f"{s['check_in']} to {s['check_out']} for 2 adults")
    quote = next(t for t in replies(mob) if "Price:" in t)
    assert "GST" not in quote and "tax" not in quote


def test_guest_changes_the_booking_name_on_whatsapp(client, R):
    s = fresh_whole(1)
    mob = new_mobile()
    wa(client, mob, f"{s['check_in']} to {s['check_out']} for 2 adults", name="Ravi K")
    assert "in the name Ravi K;" in next(t for t in replies(mob) if "Price:" in t)
    wa(client, mob, "NAME ravi kumar")
    assert replies(mob)[-1] == ("Thank you. The booking will be made in the name Ravi Kumar. "
                                "Reply YES to reserve the dates I quoted.")
    c = conv(mob)
    assert scalar("SELECT full_name FROM resort_app.customers WHERE id = :c", c=c.customer_id) == "Ravi Kumar"
    wa(client, mob, "yes")
    ref = scalar("SELECT b.booking_reference FROM resort_app.bookings b JOIN resort_app.enquiries e "
                 "ON e.booking_id = b.id WHERE e.id = :e", e=c.enquiry_id)
    assert ref
    assert scalar("SELECT c.full_name FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id "
                  "WHERE b.booking_reference = :r", r=ref) == "Ravi Kumar"


def test_staff_correct_the_name_in_the_inbox(client, h):
    mob = new_mobile()
    wa(client, mob, "hello", name="Chinnu")
    cid = conv(mob).id
    r = client.post(f"/api/staff/whatsapp/{cid}/name", headers=h["reservations1"], json={"full_name": "  Lakshmi  Priya "})
    assert r.status_code == 200, r.text
    assert r.json()["guest"] == "Lakshmi Priya"
    assert client.post(f"/api/staff/whatsapp/{cid}/name", headers=h["reservations1"],
                       json={"full_name": "x"}).status_code == 422
    assert scalar("SELECT count(*) FROM resort_app.audit_logs WHERE entity_name = 'customers' AND action = 'UPDATE_NAME' "
                  "AND after_data->>'full_name' = 'Lakshmi Priya'") == 1
