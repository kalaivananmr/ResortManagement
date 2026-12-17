"""Change request of 12 Dec 2026 (second): on WhatsApp the guest pays the villa's UPI ID by the QR code only and
sends the payment screenshot (or types the UPI reference). The screenshot is kept, the UPI reference is read from it
and recorded, and the guest is told the confirmation follows after the bank account is checked in business hours.
The resort's own WhatsApp number gets "payment received? Yes / No": Yes confirms the booking, villa stay or
corporate day outing, and the guest gets the confirmation with the terms and conditions PDF."""
from __future__ import annotations

import base64
import io
from datetime import timedelta

import pytest

from app.services import chatbot, payment_check, upi_proof
from tests.booking_helpers import THU, guest_token, new_mobile, night
from tests.pay_helpers import fresh_whole, scalar, sql
from tests.test_cr_dec08 import corporate, corporate_tax, outing  # noqa: F401 - fixtures
from tests.test_cr_dec12 import _out
from tests.test_operations import R  # noqa: F401 - R is a fixture
from tests.test_whatsapp import conv, wa

OWNER = "+919000012345"


@pytest.fixture
def owner_and_upi():
    """The villa's UPI ID and the resort's payment check WhatsApp number (Property details)."""
    before = sql("SELECT upi_ids::text, payment_check_mobile FROM resort_app.resorts").first()
    sql("""UPDATE resort_app.resorts SET upi_ids = '[{"upi_id": "muttram@okhdfc", "label": "Main"}]'::jsonb,
           payment_check_mobile = :m""", m=OWNER)
    yield OWNER
    sql("UPDATE resort_app.resorts SET upi_ids = CAST(:u AS jsonb), payment_check_mobile = :m",
        u=before[0], m=before[1])


def screenshot(ref: str = "412345678901", amount: str = "1,000") -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (720, 900), "white")
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("DejaVuSans.ttf", 34)
    except OSError:
        f = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 34)
    for i, t in enumerate(["Payment successful", f"₹{amount}", "Paid to Muttram", "muttram@okhdfc",
                           "UPI transaction ID", ref]):
        d.text((40, 60 + i * 90), t, fill="black", font=f)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def send_picture(client, mobile, png: bytes, caption: str | None = None):
    r = client.post("/api/sim-whatsapp/image", json={"mobile": mobile, "name": "Pay Guest", "caption": caption,
                                                     "data": base64.b64encode(png).decode(), "mime_type": "image/png"})
    assert r.status_code == 200, r.text
    return r.json()["messages"]


def tap(client, mobile, payload: str, title="Yes, received"):
    r = client.post("/api/sim-whatsapp/button", json={"mobile": mobile, "name": "Owner", "id": payload,
                                                      "title": title})
    assert r.status_code == 200, r.text
    return r.json()["messages"]


def owner_check(pay_id: int):
    return sql("SELECT payload, status FROM resort_app.notifications WHERE event_code = 'PAYMENT_CHECK' AND "
               "(payload->>'payment_id')::bigint = :p ORDER BY id DESC LIMIT 1", p=pay_id).first()


def reserve(client, mob, nights=2):
    s = fresh_whole(nights)
    wa(client, mob, f"{s['check_in']} to {s['check_out']} for 2 adults", name="UPI Guest")
    wa(client, mob, "yes")
    ref = sql("SELECT b.booking_reference FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = "
              "b.customer_id WHERE c.mobile_e164 = :m", m=mob).scalar()
    assert ref, _out(mob)
    return ref


def events(ref):
    return {r[0] for r in sql("SELECT event_code FROM resort_app.notifications WHERE booking_id = (SELECT id FROM "
                              "resort_app.bookings WHERE booking_reference = :r)", r=ref).all()}


# ---------------------------------------------------------------- reading the reference

def test_upi_reference_is_found_in_what_guests_write():
    assert chatbot.upi_reference("paid. utr 412345678901") == "412345678901"
    assert chatbot.upi_reference("412345678901") == "412345678901"
    assert chatbot.upi_reference("4123 4567 8901") == "412345678901"
    assert chatbot.upi_reference("919876543210") is None              # a mobile number with 91 in front
    assert chatbot.upi_reference("upi ref 919876543210") == "919876543210"
    assert chatbot.upi_reference("call me on +919876543210") is None
    assert chatbot.upi_reference("22 to 24 march for 2 adults") is None
    assert chatbot.upi_reference("1234567890123") is None              # 13 digits is not a UPI reference


def test_reference_and_amount_are_read_from_screenshot_text():
    r = upi_proof.read_text("Payment successful\n1,000\nPaid to Muttram\nUPI transaction ID\n412345678901\n"
                            "Google transaction ID\nCICAgMDQ8sabcd")
    assert r.reference == "412345678901" and r.amount == 1000
    r = upi_proof.read_text("Rs. 2,500.00 paid\nTransaction ID T2412121234567890123\nUTR: 5123 4567 8901")
    assert r.reference == "512345678901" and r.amount == 2500
    with pytest.raises(ValueError):
        upi_proof.check_image(b"%PDF-1.4", "application/pdf")


@pytest.mark.skipif(upi_proof.tesseract() is None, reason="Tesseract OCR is not installed here")
def test_reference_is_read_from_a_real_picture():
    r = upi_proof.read(screenshot("612345678909"))
    assert r.reference == "612345678909"


# ---------------------------------------------------------------- QR only, screenshot, check, Yes

def test_qr_only_then_screenshot_then_the_resort_says_yes_and_the_villa_is_booked(client, h, R, owner_and_upi):
    mob = new_mobile()
    ref = reserve(client, mob)
    kind, msg = _out(mob)[-1]
    assert kind == "image" and "Scan this QR code" in msg and "muttram@okhdfc" in msg
    assert "secure link" not in msg and "send the payment screenshot here" in msg          # QR to the villa's UPI only
    assert scalar("SELECT count(*) FROM resort_app.payment_links WHERE booking_id = (SELECT id FROM "
                  "resort_app.bookings WHERE booking_reference = :r)", r=ref) == 0

    send_picture(client, mob, screenshot("712345678901"))
    reply = _out(mob)[-1][1]
    assert reply.startswith("Thank you. We received UPI reference 712345678901") or \
        reply.startswith("Thank you. We received your payment screenshot"), reply
    assert ref in reply and "We will check our bank account and share your confirmation here" in reply
    assert "business hours" in reply and "Your dates stay held until" in reply
    pay = sql("SELECT p.id, p.status, p.amount, p.offline_reference, u.display_name FROM resort_app.payments p JOIN "
              "resort_app.users u ON u.id = p.recorded_by_user_id WHERE p.booking_id = (SELECT id FROM "
              "resort_app.bookings WHERE booking_reference = :r)", r=ref).first()
    assert pay.status == "PENDING" and pay.display_name == "WhatsApp assistant"
    if upi_proof.tesseract():
        assert pay.offline_reference == "712345678901"                  # read from the screenshot
    proof = sql("SELECT id, mime_type, payment_id FROM resort_app.payment_proofs WHERE payment_id = :p", p=pay.id).first()
    assert proof.mime_type == "image/png"
    left = scalar("SELECT a.hold_expires_at - now() FROM resort_app.inventory_allocations a JOIN resort_app.bookings b "
                  "ON b.inventory_allocation_id = a.id WHERE b.booking_reference = :r", r=ref)
    assert left > timedelta(hours=23)

    # The resort's WhatsApp number: the details, the screenshot and Yes / No.
    chk = owner_check(pay.id)
    assert chk.payload["to"] == OWNER and chk.payload["proof_id"] == proof.id
    assert f"Booking {ref}" in chk.payload["body"] and "Has this amount reached the bank account?" in chk.payload["body"]
    yes, no = chk.payload["buttons"]
    assert yes["title"] == "Yes, received" and no["title"] == "No, not received"

    # Another number cannot answer, nor a changed button.
    other = new_mobile()
    tap(client, other, yes["id"])
    assert "Only the resort's payment check number" in _out(other)[-1][1]
    tap(client, OWNER, yes["id"][:-2] + "00")
    assert "Only the resort's payment check number" in _out(OWNER)[-1][1]
    assert scalar("SELECT status::text FROM resort_app.bookings WHERE booking_reference = :r", r=ref) == "PENDING_PAYMENT"

    thread = tap(client, OWNER, yes["id"])
    assert any(m.get("buttons") and m.get("proof_token") for m in thread)      # the phone shows picture and buttons
    assert f"Booking {ref} is confirmed" in _out(OWNER)[-1][1]
    assert "terms and conditions PDF have been sent" in _out(OWNER)[-1][1]
    assert scalar("SELECT status::text FROM resort_app.bookings WHERE booking_reference = :r", r=ref) == "CONFIRMED"
    assert {"BOOKING_CONFIRMED", "PAYMENT_RECEIVED", "BOOKING_RULES"} <= events(ref)
    assert scalar("SELECT u.display_name FROM resort_app.payments p JOIN resort_app.users u ON u.id = "
                  "p.verified_by_user_id WHERE p.id = :p", p=pay.id) == "Resort WhatsApp (payment check)"
    tap(client, OWNER, yes["id"])                                                # tapped twice: nothing more
    assert "was already verified" in _out(OWNER)[-1][1]


def test_the_resort_says_no_and_the_guest_is_told(client, h, R, owner_and_upi):
    mob = new_mobile()
    ref = reserve(client, mob)
    wa(client, mob, "Paid. UTR 812345678901")
    assert "We received UPI reference 812345678901" in _out(mob)[-1][1]
    wa(client, mob, "812345678901")                                               # sent again: not twice
    assert "is being checked with our bank account" in _out(mob)[-1][1]
    pay_id = scalar("SELECT id FROM resort_app.payments WHERE offline_reference = '812345678901'")
    _, no = owner_check(pay_id).payload["buttons"]
    tap(client, OWNER, no["id"], "No, not received")
    assert f"Marked not received: booking {ref}" in _out(OWNER)[-1][1]
    assert scalar("SELECT status::text FROM resort_app.payments WHERE id = :p", p=pay_id) == "FAILED"
    assert scalar("SELECT status::text FROM resort_app.bookings WHERE booking_reference = :r", r=ref) == "PENDING_PAYMENT"
    assert "PAYMENT_NOT_RECEIVED" in events(ref)


def test_picture_without_a_booking_gets_the_usual_reply(client, R, owner_and_upi):
    mob = new_mobile()
    send_picture(client, mob, screenshot("912345678901"))
    assert scalar("SELECT count(*) FROM resort_app.payment_proofs WHERE conversation_id = :c", c=conv(mob).id) == 0
    assert scalar("SELECT count(*) FROM resort_app.payments WHERE offline_reference = '912345678901'") == 0


def test_corporate_outing_paid_by_qr_is_confirmed_with_its_terms(client, h, R, corporate, corporate_tax,
                                                                 owner_and_upi):
    token, mob = guest_token(client)
    r = client.post("/api/holds", headers={"X-Guest-Token": token},
                    json={**outing(night(THU, 210), 20), "full_name": "Corporate Lead", "accept_terms": True})
    assert r.status_code == 201, r.text
    ref = r.json()["reference"]
    shared = client.post(f"/api/staff/bookings/{ref}/share-whatsapp", headers=h["reservations1"])   # QR on WhatsApp
    assert shared.status_code == 200, shared.text
    send_picture(client, mob, screenshot("312345678901"), caption="UTR 312345678901")
    assert "We received UPI reference 312345678901" in _out(mob)[-1][1]
    pay_id = scalar("SELECT id FROM resort_app.payments WHERE offline_reference = '312345678901'")
    body = owner_check(pay_id).payload["body"]
    assert "Corporate day outing on" in body
    yes, _ = owner_check(pay_id).payload["buttons"]
    tap(client, OWNER, yes["id"])
    assert f"Booking {ref} is confirmed: Corporate day outing" in _out(OWNER)[-1][1]
    assert scalar("SELECT status::text FROM resort_app.bookings WHERE booking_reference = :r", r=ref) == "CONFIRMED"
    assert {"BOOKING_CONFIRMED", "BOOKING_RULES"} <= events(ref)


def test_staff_record_upi_for_a_held_phone_booking_and_a_second_person_confirms(client, h, R):
    from tests.test_payments import staff_booking
    b = staff_booking(client, h, R)
    ref, price = b["reference"], b["price"]
    assert b["status"] == "PENDING_PAYMENT"
    url = f"/api/staff/bookings/{ref}/offline-payments"
    odd = client.post(url, headers=h["frontdesk1"], json={"amount": "1", "method": "UPI", "reference": "612345678901"})
    assert odd.status_code == 422 and "advance" in odd.text
    r = client.post(url, headers=h["frontdesk1"],
                    json={"amount": str(price["non_refundable"]), "method": "UPI", "reference": "612345678901"})
    assert r.status_code == 201, r.text
    again = client.post(url, headers=h["frontdesk1"],
                        json={"amount": str(price["non_refundable"]), "method": "UPI", "reference": "612345678901"})
    assert again.status_code == 409
    ok = client.post(f"/api/staff/offline-payments/{r.json()['id']}/verify", json={"approve": True},
                     headers=h["accounts1"])
    assert ok.status_code == 200, ok.text
    assert scalar("SELECT status::text FROM resort_app.bookings WHERE booking_reference = :r", r=ref) == "CONFIRMED"


def test_property_details_keep_the_payment_check_number(client, h):
    cur = client.get("/api/admin/resort", headers=h["admin1"]).json()
    body = {k: cur[k] for k in ("name", "timezone", "legal_name", "gstin", "billing_address", "state_name",
                                "invoice_prefix")}
    bad = client.put("/api/admin/resort", headers=h["admin1"], json={**body, "payment_check_mobile": "12"})
    assert bad.status_code == 422
    ok = client.put("/api/admin/resort", headers=h["admin1"], json={**body, "payment_check_mobile": "98450 12345"})
    assert ok.status_code == 200 and ok.json()["payment_check_mobile"] == "+919845012345"
    off = client.put("/api/admin/resort", headers=h["admin1"], json={**body, "payment_check_mobile": ""})
    assert off.json()["payment_check_mobile"] is None
    assert payment_check.check_mobile(type("R", (), {"payment_check_mobile": None})()) is None
