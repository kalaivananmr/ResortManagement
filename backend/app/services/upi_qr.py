"""UPI QR code for a booking (change request of 4 Dec 2026).

Staff make a QR code for the amount to pay, from the resort's main UPI ID (the first one under Resort
configuration > Property details), show it on the booking page and send it to the guest on WhatsApp.
Any UPI app opens the standard UPI payment link inside it (upi://pay?pa=...&am=...) with the amount filled in.

The money does not pass through this system: when the guest has paid, staff record it under Offline payments
(UPI, with the UPI reference). WhatsApp allows an image only inside the 24-hour customer-service window.
"""
from __future__ import annotations

import base64
import io
from decimal import Decimal
from urllib.parse import quote, urlencode

import segno
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import Booking, Customer
from app.services import messaging
from app.services.audit import write_audit
from app.services.pricing import money

PAYABLE = ("PENDING_PAYMENT", "CONFIRMED", "CHECKED_IN")


def main_upi(resort: Resort) -> dict:
    ids = resort.upi_ids or []
    if not ids:
        raise HTTPException(409, "No UPI ID is set. Add the resort's UPI ID under Resort configuration > "
                                 "Property details (the first one is used for QR codes).")
    return ids[0]


def default_amount(b: Booking) -> Decimal:
    """A booking still on hold pays its advance; a confirmed booking pays what is due."""
    if b.status == "PENDING_PAYMENT":
        return money(b.non_refundable_amount or b.total_amount or 0)
    return money(b.amount_due or 0)


def upi_link(upi_id: str, payee: str, amount: Decimal, note: str) -> str:
    """NPCI UPI deep link. The payee name and note are shown in the guest's UPI app."""
    params = {"pa": upi_id, "pn": payee[:50], "am": f"{money(amount):.2f}", "cu": "INR", "tn": note[:80]}
    return "upi://pay?" + urlencode(params, quote_via=quote)


def qr_png(data: str) -> bytes:
    buf = io.BytesIO()
    segno.make(data, error="m", micro=False).save(buf, kind="png", scale=8, border=4)
    return buf.getvalue()


def _checked(b: Booking, amount: Decimal | None) -> Decimal:
    if b.status not in PAYABLE:
        raise HTTPException(409, f"Nothing can be collected on a booking that is {b.status.replace('_', ' ').lower()}")
    amt = money(amount) if amount is not None else default_amount(b)
    if amt <= 0:
        raise HTTPException(409, "Nothing is due on this booking")
    limit = money(b.total_amount or 0) if b.status == "PENDING_PAYMENT" else money(b.amount_due or 0)
    if amt > limit:
        raise HTTPException(422, f"The amount cannot be more than ₹{limit:,.2f} (what is due on this booking)")
    return amt


def for_booking(db: Session, resort: Resort, b: Booking, amount: Decimal | None) -> dict:
    amt = _checked(b, amount)
    upi = main_upi(resort)
    link = upi_link(upi["upi_id"], resort.name, amt, f"Booking {b.booking_reference}")
    customer = db.get(Customer, b.customer_id)
    return {"reference": b.booking_reference, "amount": amt, "default_amount": default_amount(b),
            "upi_id": upi["upi_id"], "upi_label": upi.get("label"), "payee": resort.name, "upi_link": link,
            "qr_png_base64": base64.b64encode(qr_png(link)).decode(),
            "mobile": customer.mobile_e164 if customer else None,
            "whatsapp_window_open": messaging.window_open(db, resort.id, customer.mobile_e164 if customer else None)}


def caption(resort: Resort, b: Booking, amt: Decimal, upi_id: str) -> str:
    return (f"{resort.name}: booking {b.booking_reference}\n"
            f"Amount to pay: ₹{amt:,.2f}\n"
            f"Scan this QR code with any UPI app (GPay, PhonePe, Paytm, BHIM), or pay to UPI ID {upi_id}.\n"
            f"Please reply with the UPI reference number after paying.")


def send(db: Session, resort: Resort, b: Booking, amount: Decimal | None, actor: int) -> dict:
    """Send the QR code to the guest's WhatsApp, inside the 24-hour window, and record it in the conversation."""
    info = for_booking(db, resort, b, amount)
    to = info["mobile"]
    if not to:
        raise HTTPException(409, "This booking has no mobile number")
    if not info["whatsapp_window_open"]:
        raise HTTPException(409, "WhatsApp allows a QR code image only within 24 hours of the guest's last message. "
                                 "Ask the guest to send a message to the resort's WhatsApp first, or send a payment link.")
    text_ = caption(resort, b, info["amount"], info["upi_id"])
    msg_id = messaging.whatsapp_sender().send_image(to, base64.b64decode(info["qr_png_base64"]), text_,
                                                     f"upi-{b.booking_reference}.png")
    conv = db.execute(text("SELECT id, enquiry_id FROM resort_app.whatsapp_conversations WHERE resort_id = :r AND "
                           "wa_contact_e164 = :m ORDER BY (state <> 'CLOSED') DESC, id DESC LIMIT 1"),
                      {"r": resort.id, "m": to}).first()
    db.execute(text(
        "INSERT INTO resort_app.whatsapp_messages (enquiry_id, conversation_id, provider_message_id, direction, "
        "message_type, message_text, delivery_status, sender, sent_by_user_id) "
        "VALUES (:e, :c, :m, 'OUTBOUND', 'image', :x, 'SENT', 'STAFF', :u)"),
        {"e": conv.enquiry_id if conv else None, "c": conv.id if conv else None, "m": msg_id, "x": text_, "u": actor})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=b.booking_reference,
                action="UPI_QR_SENT", before=None,
                after={"amount": str(info["amount"]), "upi_id": info["upi_id"], "to": to, "message_id": msg_id})
    return {"sent": True, "message_id": msg_id, "to": to, "amount": info["amount"], "upi_id": info["upi_id"]}
