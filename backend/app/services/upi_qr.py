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
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
from urllib.parse import quote, urlencode

import segno
from fastapi import HTTPException
from sqlalchemy import select, text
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
            f"After paying, send the payment screenshot here.")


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
    _record(db, resort, b, to, "UPI_QR", text_, msg_id, info["upi_link"], actor)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=b.booking_reference,
                action="UPI_QR_SENT", before=None,
                after={"amount": str(info["amount"]), "upi_id": info["upi_id"], "to": to, "message_id": msg_id})
    return {"sent": True, "message_id": msg_id, "to": to, "amount": info["amount"], "upi_id": info["upi_id"]}


def _record(db: Session, resort: Resort, b: Booking, to: str, event: str, body: str, msg_id: str,
            upi: str | None, actor: int, sender: str = "STAFF") -> None:
    """Record a message sent to the guest: in the notification log (with the UPI link, so the WhatsApp simulator
    can show the QR picture) and in the guest's WhatsApp conversation, if there is one."""
    nid = db.execute(text(
        "INSERT INTO resort_app.notifications (resort_id, booking_id, customer_id, event_code, channel, dedupe_key, "
        "payload, status, attempts, provider_message_id, sent_at) VALUES (:r, :b, :c, :e, 'WHATSAPP', :k, "
        "CAST(:p AS jsonb), 'SENT', 1, :m, now()) RETURNING id"),
        {"r": resort.id, "b": b.id, "c": b.customer_id, "e": event, "k": f"{event.lower()}:{msg_id}",
         "p": json.dumps({"to": to, "body": body, "upi_link": upi}), "m": msg_id}).scalar()
    conv = db.execute(text("SELECT id, enquiry_id FROM resort_app.whatsapp_conversations WHERE resort_id = :r AND "
                           "wa_contact_e164 = :m ORDER BY (state <> 'CLOSED') DESC, id DESC LIMIT 1"),
                      {"r": resort.id, "m": to}).first()
    db.execute(text(
        "INSERT INTO resort_app.whatsapp_messages (enquiry_id, conversation_id, provider_message_id, direction, "
        "message_type, message_text, delivery_status, sender, sent_by_user_id, notification_id) "
        "VALUES (:e, :c, :m, 'OUTBOUND', :t, :x, 'SENT', :s, :u, :n)"),
        {"e": conv.enquiry_id if conv else None, "c": conv.id if conv else None, "m": msg_id,
         "t": "image" if upi else "text", "x": body, "s": sender, "u": None if sender == "BOT" else actor, "n": nid})


def share_payment(db: Session, resort: Resort, b: Booking, actor: int, *, intro: str | None = None,
                  sender: str = "STAFF") -> dict:
    """9 Dec 2026: after a booking is held, staff share the way to pay on the guest's WhatsApp in one message:
    the secure payment link (if one is open) and the UPI QR code (if the resort has a UPI ID).

    The guest asked for it on the call, so it is sent as a reply to the guest. With the real WhatsApp connection
    a picture or free text is allowed only within 24 hours of the guest's last message; outside that window the
    payment link still goes by the approved template when the dates are held."""
    from app.models_payments import PaymentLink
    from app.services.whatsapp import simulator_enabled
    if b.status not in PAYABLE:
        raise HTTPException(409, f"Nothing can be collected on a booking that is {b.status.replace('_', ' ').lower()}")
    customer = db.get(Customer, b.customer_id)
    to = customer.mobile_e164 if customer else None
    if not to:
        raise HTTPException(409, "This booking has no mobile number")
    sim = simulator_enabled()
    if not sim and not messaging.window_open(db, resort.id, to):
        raise HTTPException(409, "WhatsApp allows the QR code only within 24 hours of the guest's last message. "
                                 "The payment link was sent by the approved template; ask the guest to message the "
                                 "resort's WhatsApp to receive the QR code.")
    link = db.execute(select(PaymentLink).where(PaymentLink.booking_id == b.id, PaymentLink.status == "CREATED",
                                                PaymentLink.expires_at > datetime.now(timezone.utc))
                      .order_by(PaymentLink.id.desc()).limit(1)).scalar()
    amount = money(link.amount) if link else default_amount(b)
    upi = (resort.upi_ids or [None])[0]
    if upi:      # 12 Dec 2026: payments on WhatsApp go to the villa's UPI ID by the QR code only
        link = None
    if amount <= 0:
        raise HTTPException(409, "Nothing is due on this booking")
    nights = f"{b.check_in:%d %b %Y}" if b.package_code == "CORPORATE" else f"{b.check_in:%d %b} to {b.check_out:%d %b %Y}"
    lines = [f"{resort.name}: booking {b.booking_reference} ({nights})", f"Amount to pay: ₹{amount:,.2f}"]
    if link and link.short_url:
        until = link.expires_at.astimezone(ZoneInfo(resort.timezone)).strftime("%d %b %Y, %I:%M %p")
        lines.append(f"Pay online with this secure link: {link.short_url} (your dates are held until {until})")
    upi_url = None
    if upi:
        upi_url = upi_link(upi["upi_id"], resort.name, amount, f"Booking {b.booking_reference}")
        lines.append(f"Scan this QR code with any UPI app (GPay, PhonePe, Paytm, BHIM), or pay to UPI ID "
                     f"{upi['upi_id']}. After paying, send the payment screenshot here.")
    if not (link and link.short_url) and not upi_url:
        raise HTTPException(409, "There is no open payment link and no UPI ID is set (Resort configuration > "
                                 "Property details), so there is nothing to share")
    body = "\n".join(([intro, ""] if intro else []) + lines)      # 12 Dec 2026: the chatbot's reservation note
    wa = messaging.whatsapp_sender()
    msg_id = (wa.send_image(to, qr_png(upi_url), body, f"upi-{b.booking_reference}.png") if upi_url
              else wa.send_text(to, body))
    _record(db, resort, b, to, "PAYMENT_SHARE", body, msg_id, upi_url, actor, sender)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=b.booking_reference,
                action="PAYMENT_SHARED_WHATSAPP", before=None,
                after={"amount": str(amount), "to": to, "link": link.short_url if link else None,
                       "qr": bool(upi_url), "message_id": msg_id})
    return {"sent": True, "to": to, "amount": amount, "link": link.short_url if link else None, "qr": bool(upi_url),
            "message_id": msg_id, "simulator": sim}
