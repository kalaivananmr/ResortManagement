"""Change requests of 9 Dec 2026: the villa is let only as a whole, and rooms are no longer shown anywhere.

Uses weeks 207-208 and 209 (a whole-villa stay blocks every room, so no other test may use those days)."""
from decimal import Decimal

from tests.booking_helpers import THU, TUE, guest_token, hold, new_mobile, night, stay
from tests.conftest import editable
from tests.pay_helpers import sql
from tests.test_cr_dec08 import outing
from tests.test_food import option, sel


def test_lists_show_the_whole_villa_not_room_names(client, h):
    assert client.get("/api/branding").json()["property_type"] == "Villa"
    token, _ = guest_token(client)
    r = hold(client, stay(night(TUE, 207), rooms=(), whole=True), token)
    assert r.status_code == 201, r.text
    ref = r.json()["reference"]

    rows = client.get("/api/staff/bookings", headers=h["reservations1"]).json()
    (row,) = [b for b in rows if b["reference"] == ref]
    assert row["rooms"] == "Whole villa"

    (mine,) = [b for b in client.get("/api/my/bookings", headers={"X-Guest-Token": token}).json() if b["reference"] == ref]
    assert mine["rooms"] == "Whole villa"


def test_a_quote_for_the_whole_villa_names_the_villa(client):
    q = client.post("/api/quotes", json=stay(night(TUE, 207), rooms=(), whole=True)).json()
    assert q["whole_resort"] is True
    assert all(line["description"].startswith("Whole villa") for line in q["lines"]
               if line["line_type"] == "WHOLE_RESORT_NIGHT")


# ---------------------------------------------------------------- GST can be switched off (9 Dec 2026)

def test_gst_switched_off_adds_no_tax_to_the_stay_and_meals(client, h, current_config):
    s = stay(night(TUE, 208), rooms=(), whole=True)
    lunch = option(client, s, 0, "LUNCH", "South Indian Meals")
    with_gst = client.post("/api/quotes", json={**s, "food": [sel(s, 0, "LUNCH", lunch)]}).json()
    assert Decimal(str(with_gst["tax_total"])) > 0

    r = client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
                   json=editable(current_config, gst_enabled=False))
    assert r.status_code == 200, r.text
    q = client.post("/api/quotes", json={**s, "food": [sel(s, 0, "LUNCH", lunch)]})
    assert q.status_code == 200, q.text
    q = q.json()
    assert Decimal(str(q["tax_total"])) == 0 and q["tax_summary"] == []
    assert all(Decimal(str(ln["tax_amount"])) == 0 for ln in q["lines"])
    assert Decimal(str(q["subtotal"])) == Decimal(str(with_gst["subtotal"]))   # the price itself is unchanged


def test_gst_switched_off_needs_no_tax_rule_for_the_corporate_package(client, h, current_config):
    r = client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
                   json=editable(current_config, gst_enabled=False, corporate_enabled=True,
                                 corporate_min_persons=10, corporate_max_persons=60))
    assert r.status_code == 200, r.text
    q = client.post("/api/quotes", json=outing(night(TUE, 208), 20))
    assert q.status_code == 200, q.text
    assert Decimal(str(q.json()["tax_total"])) == 0
    assert Decimal(str(q.json()["subtotal"])) == Decimal("36000")


def test_admin_removes_a_tax_rule(client, h):
    sql("INSERT INTO resort_app.tax_rules (resort_id, tax_name, tax_rate, calculation_mode, applies_to, valid_from, "
        "sac_code) SELECT id, 'Removable tax (test)', 1, 'EXCLUSIVE', 'SERVICE', DATE '2020-01-01', '996311' "
        "FROM resort_app.resorts")
    (t,) = [t for t in client.get("/api/admin/tax-rules", headers=h["admin1"]).json()
            if t["tax_name"] == "Removable tax (test)"]
    assert client.post(f"/api/admin/tax-rules/{t['id']}/end", json={"deactivate": True},
                       headers=h["reservations1"]).status_code == 403
    r = client.post(f"/api/admin/tax-rules/{t['id']}/end", json={"deactivate": True}, headers=h["admin1"])
    assert r.status_code == 200 and r.json()["is_active"] is False


# ---------------------------------------------------------------- no tax rule never blocks a booking (9 Dec 2026)

def test_booking_is_allowed_without_any_tax_rule(client, h, current_config):
    """Before: "422: No tax rule applies to the corporate package ..." and "Tax rules are not set up". Now a line that
    no tax rule applies to is simply not taxed, with GST switched on."""
    r = client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
                   json=editable(current_config, gst_enabled=True, corporate_enabled=True,
                                 corporate_min_persons=10, corporate_max_persons=60))
    assert r.status_code == 200, r.text
    off = [row.id for row in sql("UPDATE resort_app.tax_rules SET is_active = FALSE WHERE is_active RETURNING id")]
    try:
        corp = client.post("/api/quotes", json=outing(night(THU, 208), 20))
        assert corp.status_code == 200, corp.text
        assert Decimal(str(corp.json()["tax_total"])) == 0 and Decimal(str(corp.json()["subtotal"])) == Decimal("36000")

        s = stay(night(THU, 207), rooms=(), whole=True)
        q = client.post("/api/quotes", json=s)
        assert q.status_code == 200, q.text
        assert Decimal(str(q.json()["tax_total"])) == 0 and q.json()["tax_summary"] == []
        token, _ = guest_token(client)
        r = hold(client, s, token)
        assert r.status_code == 201, r.text
    finally:
        if off:
            sql("UPDATE resort_app.tax_rules SET is_active = TRUE WHERE id = ANY(:ids)", ids=off)


# ---------------------------------------------------------------- payment link and QR code on WhatsApp (9 Dec 2026)

def test_staff_share_the_payment_link_and_qr_code_on_whatsapp(client, h):
    before = sql("SELECT upi_ids::text FROM resort_app.resorts").scalar()
    sql("""UPDATE resort_app.resorts SET upi_ids = '[{"upi_id": "lakshmiresort@okhdfc", "label": "Main"}]'::jsonb""")
    try:
        mobile = new_mobile()
        b = client.post("/api/staff/bookings", headers=h["reservations1"], json={
            **stay(night(TUE, 209), rooms=(), whole=True), "full_name": "Phone Guest", "mobile": mobile,
            "channel": "VOICE", "terms_read_to_guest": True, "payment_option": "ADVANCE", "send_whatsapp": True})
        assert b.status_code == 201, b.text
        ref = b.json()["reference"]
        link = b.json()["payment_detail"]["links"][0]["url"]

        # No 24-hour window is needed in the simulator: the guest is on the phone and asked for it.
        r = client.post(f"/api/staff/bookings/{ref}/share-whatsapp", json={}, headers=h["reservations1"])
        assert r.status_code == 200, r.text
        out = r.json()
        # 12 Dec 2026 (second): with a UPI ID set, WhatsApp payments go to the villa's UPI ID by the QR code only.
        assert out["to"] == mobile and out["qr"] is True and out["link"] is None and out["simulator"] is True

        # The guest's phone (the simulator) shows one message with the QR picture, and asks for the screenshot.
        thread = client.post("/api/sim-whatsapp/open", json={"mobile": mobile}).json()["messages"]
        (m,) = [m for m in thread if m["has_qr"]]
        assert ref in m["message_text"] and link not in m["message_text"] and "lakshmiresort@okhdfc" in m["message_text"]
        assert "send the payment screenshot here" in m["message_text"]
        png = client.get(f"/api/sim-whatsapp/media/{m['id']}")
        assert png.status_code == 200 and png.content[1:4] == b"PNG"
        assert sql("SELECT count(*) FROM resort_app.audit_logs WHERE action = 'PAYMENT_SHARED_WHATSAPP' "
                   "AND entity_id = :r", r=ref).scalar() == 1

        # Guests cannot use it.
        assert client.post(f"/api/staff/bookings/{ref}/share-whatsapp", json={},
                           headers=h["guest1"]).status_code == 403
    finally:
        sql("UPDATE resort_app.resorts SET upi_ids = CAST(:v AS jsonb)", v=before)


def test_share_without_a_upi_id_sends_the_payment_link_only(client, h):
    before = sql("SELECT upi_ids::text FROM resort_app.resorts").scalar()
    sql("UPDATE resort_app.resorts SET upi_ids = '[]'::jsonb")
    try:
        mobile = new_mobile()
        b = client.post("/api/staff/bookings", headers=h["reservations1"], json={
            **stay(night(THU, 209), rooms=(), whole=True), "full_name": "Link Only", "mobile": mobile,
            "channel": "VOICE", "terms_read_to_guest": True, "payment_option": "ADVANCE", "send_whatsapp": True})
        assert b.status_code == 201, b.text
        r = client.post(f"/api/staff/bookings/{b.json()['reference']}/share-whatsapp", json={},
                        headers=h["reservations1"])
        assert r.status_code == 200 and r.json()["qr"] is False and r.json()["link"]
    finally:
        sql("UPDATE resort_app.resorts SET upi_ids = CAST(:v AS jsonb)", v=before)
