"""WhatsApp Business Platform (A12, B6.12.9): webhook, conversations, chatbot hand-off to staff, opt-in.

Inbound flow (A12.1): Meta calls POST /api/webhooks/whatsapp with a signed body (X-Hub-Signature-256 = HMAC-SHA256
of the raw body with the app secret). Each message is stored once (provider message id is unique, so Meta's
retries are harmless), the customer and an enquiry (channel WHATSAPP) are found or created, and - while the
conversation is with the bot - the chatbot answers. Replies go through the notification outbox (B8.7).

Handover (A12.2): the conversation moves to HANDOVER_PENDING with a reason; staff take it (WITH_STAFF), reply
inside the 24-hour window, hand it back to the bot or close it. Assignments are kept in enquiry_assignments.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Resort
from app.services import chatbot, holds, messaging, payment_check
from app.services.audit import write_audit
from app.services.config_service import effective_config
from app.services.otp import normalise_mobile

PRICE_WORDS = r"(₹|\mrs\.?\s*[0-9]|\minr\M|rupee)"   # same rule as the database CHECK on approved answers


def now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- webhook

def signature(raw: bytes) -> str:
    return "sha256=" + hmac.new(settings.whatsapp_app_secret.encode(), raw, hashlib.sha256).hexdigest()


def verify(raw: bytes, header: str | None) -> None:
    if not header or not hmac.compare_digest(header, signature(raw)):
        raise HTTPException(401, "Invalid webhook signature")


def handle_webhook(db: Session, resort: Resort, payload: dict) -> list[int]:
    """Process one Meta webhook body (messages and delivery statuses). Returns the conversations touched."""
    touched = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            v = change.get("value", {})
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in v.get("contacts", [])}
            for m in v.get("messages", []):
                cid = inbound(db, resort, m, names.get(m.get("from")))
                if cid:
                    touched.append(cid)
            for st in v.get("statuses", []):
                err = (st.get("errors") or [{}])[0].get("title")
                messaging.mark_status(db, st.get("id"), st.get("status"), err)
    return touched


def _conversation(db: Session, resort: Resort, mobile: str, name: str | None):
    conv = db.execute(text("SELECT * FROM resort_app.whatsapp_conversations WHERE resort_id = :r AND wa_contact_e164 = :m "
                           "AND state <> 'CLOSED' FOR UPDATE"), {"r": resort.id, "m": mobile}).first()
    if conv:
        return conv
    cust = holds.find_or_create_customer(db, resort, mobile, (name or "").strip() or "WhatsApp guest", None,
                                         verified=True)          # the number is verified by WhatsApp itself
    db.flush()
    eid = db.execute(text("INSERT INTO resort_app.enquiries (resort_id, customer_id, channel, enquiry_status, remarks) "
                          "VALUES (:r, :c, 'WHATSAPP', 'OPEN', 'WhatsApp conversation') RETURNING id"),
                     {"r": resort.id, "c": cust.id}).scalar()
    cid = db.execute(text("INSERT INTO resort_app.whatsapp_conversations (resort_id, customer_id, wa_contact_e164, "
                          "enquiry_id, state) VALUES (:r, :c, :m, :e, 'BOT') RETURNING id"),
                     {"r": resort.id, "c": cust.id, "m": mobile, "e": eid}).scalar()
    return db.execute(text("SELECT * FROM resort_app.whatsapp_conversations WHERE id = :i"), {"i": cid}).first()


def inbound(db: Session, resort: Resort, m: dict, name: str | None) -> int | None:
    mid = m.get("id")
    if mid and db.execute(text("SELECT 1 FROM resort_app.whatsapp_messages WHERE provider_message_id = :m"),
                          {"m": mid}).first():
        return None                                   # Meta retry: already handled
    mobile = normalise_mobile("+" + str(m.get("from", "")).lstrip("+"))
    conv = _conversation(db, resort, mobile, name)
    kind = m.get("type", "text")
    body = (m.get("text") or {}).get("body") if kind == "text" else None
    form = None     # 12 Dec 2026: the booking form, sent back from WhatsApp as an "nfm_reply"
    button = None   # 12 Dec 2026: a reply button (the resort answering the payment check)
    inter = m.get("interactive") or {}
    if kind == "interactive" and inter.get("type") == "button_reply":
        button = (inter.get("button_reply") or {}).get("id")
        body = (inter.get("button_reply") or {}).get("title")
    elif kind == "button":       # a quick-reply button of a template
        button, body = (m.get("button") or {}).get("payload"), (m.get("button") or {}).get("text")
    image = m.get("image") if kind == "image" else None
    if kind == "interactive" and inter.get("type") == "nfm_reply":
        try:
            form = json.loads((m["interactive"].get("nfm_reply") or {}).get("response_json") or "{}")
        except (TypeError, ValueError):
            form = {}
        kind = "form"
    shown = (chatbot.form_summary(form) if form is not None else body if body is not None
             else ("[Payment screenshot]" + (f" {image.get('caption')}" if image.get("caption") else "")) if image
             else f"[{kind}]")
    db.execute(text("INSERT INTO resort_app.whatsapp_messages (enquiry_id, conversation_id, provider_message_id, "
                    "direction, message_type, message_text, delivery_status, sender) VALUES (:e, :c, :m, 'INBOUND', :t, "
                    ":x, 'RECEIVED', 'CUSTOMER')"),
               {"e": conv.enquiry_id, "c": conv.id, "m": mid, "t": kind, "x": shown})
    db.execute(text("UPDATE resort_app.whatsapp_conversations SET last_inbound_at = now(), updated_at = now() "
                    "WHERE id = :i"), {"i": conv.id})
    if button and payment_check.is_answer(button):     # the resort's WhatsApp answered "payment received?"
        _reply(db, resort, conv, mid, [payment_check.answer(db, resort, mobile, button)])
        return conv.id
    if image is not None:                              # a payment screenshot, whoever has the conversation
        replies = _payment_screenshot(db, resort, conv, image)
        if replies is not None:
            _reply(db, resort, conv, mid, replies)
            return conv.id
    cfg = effective_config(db, resort.id)
    if conv.state != "BOT":
        return conv.id                                 # with staff: no automatic reply
    if not cfg.chatbot_enabled:
        _handover(db, resort, conv, None)
        return conv.id
    if form is not None:
        out = chatbot.form_submitted(db, resort, conv.bot_context, form)
    elif body is None:
        _reply(db, resort, conv, mid, [chatbot.bot_text(db, resort, "BOT_NON_TEXT")])
        return conv.id
    else:
        ctx = dict(conv.bot_context or {})
        known = db.execute(text("SELECT full_name FROM resort_app.customers WHERE id = :c"),
                           {"c": conv.customer_id}).scalar()
        ctx["guest_name"] = known if known and known != "WhatsApp guest" else None
        out = chatbot.respond(db, resort, ctx, body)
    if out.guest_name:                                   # 14 Dec 2026: the guest changed the booking name
        set_guest_name(db, resort, conv.id, out.guest_name, None)
        if out.context is not None:
            out.context["guest_name"] = out.guest_name
    if out.consent is not None:                          # A12.3: opt-in recorded before business messages
        messaging.record_consent(db, conv.customer_id, out.consent, "WHATSAPP")
    db.execute(text("UPDATE resort_app.whatsapp_conversations SET bot_context = CAST(:c AS jsonb) WHERE id = :i"),
               {"c": json.dumps(out.context or {}), "i": conv.id})
    if out.enquiry:
        _record_enquiry(db, conv.enquiry_id, out.enquiry)
    if out.reserve:
        out.replies.extend(_reserve(db, resort, conv, out.reserve))
    if out.upi_ref:
        out.replies.extend(_upi_reference(db, resort, conv, out.upi_ref))
    replies = list(out.replies)
    if out.handover:
        replies.append(_handover(db, resort, conv, out.handover, send=False))
    if out.form:     # the last text goes with the form's button
        intro = replies.pop() if replies else chatbot.bot_text(db, resort, "BOT_BOOKING_FORM")
        _reply(db, resort, conv, mid, replies)
        _reply_form(db, resort, conv, mid, intro)
    else:
        _reply(db, resort, conv, mid, replies)
    for n, doc in enumerate(out.documents or []):     # after the text it belongs to
        messaging.queue(db, resort_id=resort.id, event_code="CHATBOT_REPLY", channel="WHATSAPP",
                        to=conv.wa_contact_e164, body="Booking terms and house rules",
                        dedupe_key=f"wa:{conv.id}:{mid or uuid.uuid4().hex}:doc{n}", customer_id=conv.customer_id,
                        extra={"document": doc})
    return conv.id


def _reply_form(db: Session, resort: Resort, conv, inbound_id: str | None, intro: str) -> None:
    """12 Dec 2026: the booking form (a WhatsApp Flow): calendars for check-in and check-out, the number of adults,
    the number of children and their ages."""
    messaging.queue(db, resort_id=resort.id, event_code="CHATBOT_REPLY", channel="WHATSAPP", to=conv.wa_contact_e164,
                    body=intro, dedupe_key=f"wa:{conv.id}:{inbound_id or uuid.uuid4().hex}:form",
                    customer_id=conv.customer_id,
                    extra={"flow": {"cta": "Booking form", "token": f"booking-form:{conv.id}",
                                    "data": chatbot.form_data(db, resort)}})


# ---------------------------------------------------------------- reserving from the chat (12 Dec 2026)

def bot_user_id(db: Session, resort: Resort) -> int:
    """The "WhatsApp assistant" user that holds made by the chatbot are recorded against. It has no roles and no
    sign-in (its subject is not a Keycloak account)."""
    db.execute(text("INSERT INTO resort_app.users (resort_id, identity_provider_subject, display_name) VALUES "
                    "(:r, 'system:whatsapp-assistant', 'WhatsApp assistant') ON CONFLICT DO NOTHING"), {"r": resort.id})
    return db.execute(text("SELECT id FROM resort_app.users WHERE resort_id = :r AND "
                           "identity_provider_subject = 'system:whatsapp-assistant'"), {"r": resort.id}).scalar()


def _reserve(db: Session, resort: Resort, conv, offer: dict) -> list[str]:
    """The guest replied YES to a quote: hold the dates as a WhatsApp booking, accepted by the guest, and send the
    payment link with the UPI QR code in one message. The booking is confirmed when the payment is verified, as
    every booking; the confirmation and the rules and regulations PDF follow on WhatsApp."""
    from datetime import date as _date, timedelta
    from zoneinfo import ZoneInfo
    from app.models_booking import Booking, Customer, InventoryAllocation
    from app.services import payments, upi_qr
    from app.services.pricing import StayRequest
    from app.services.terms_service import fmt_inr
    cust = db.get(Customer, conv.customer_id)
    cfg = effective_config(db, resort.id)
    req = StayRequest(check_in=_date.fromisoformat(offer["check_in"]), check_out=_date.fromisoformat(offer["check_out"]),
                      adults=int(offer["adults"]), child_ages=list(offer.get("ages") or []),
                      room_ids=list(offer.get("room_ids") or []), whole_resort=bool(offer.get("whole", True)))
    actor = bot_user_id(db, resort)
    sp = db.begin_nested()
    try:
        b = holds.create_hold(db, resort, req, cust, holds.HoldContext(
            channel="WHATSAPP", accepted_by="CUSTOMER", actor_user_id=actor, mobile_verified=True,
            idempotency_key=f"wa-reserve:{conv.id}:{offer['quoted_at']}"), accept_terms=True)
        if b.status != "PENDING_PAYMENT":
            sp.commit()
            return [f"Your booking {b.booking_reference} is already {b.status.replace('_', ' ').lower()}."]
        b.customer_mobile_verified = True
        alloc = db.get(InventoryAllocation, b.inventory_allocation_id)
        if cfg.payment_link_validity_minutes:     # time to pay
            alloc.hold_expires_at = now() + timedelta(minutes=cfg.payment_link_validity_minutes)
            if not resort.upi_ids:    # 12 Dec 2026: with a UPI ID the guest pays the villa's UPI ID by the QR only
                payments.create_link(db, resort, b, purpose="BOOKING", option="ADVANCE", via_whatsapp=True,
                                     via_email=False, actor=actor, expires_at=alloc.hold_expires_at, notify=False)
        db.execute(text("UPDATE resort_app.enquiries SET booking_id = :b, enquiry_status = 'CONVERTED', "
                        "updated_at = now() WHERE id = :e AND booking_id IS NULL"),
                   {"b": b.id, "e": conv.enquiry_id})
        sp.commit()
    except HTTPException as e:
        sp.rollback()
        d = e.detail
        why = "; ".join(d.get("errors") or [d.get("message", "")]) if isinstance(d, dict) else str(d)
        return [f"Sorry, I could not reserve these dates: {why}. Send other dates, or reply STAFF for our team."]
    until = alloc.hold_expires_at.astimezone(ZoneInfo(resort.timezone)).strftime("%d %b, %I:%M %p")
    intro = (f"Reserved! Booking {b.booking_reference} is held for you until {until}. Total "
             f"{fmt_inr(b.total_amount)}. Pay the amount below to confirm it; the confirmation and the rules and "
             f"regulations will come here.")
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=b.booking_reference,
                action="WHATSAPP_RESERVE", before=None, after={"conversation": conv.id, "total": str(b.total_amount),
                                                               "hold_until": alloc.hold_expires_at.isoformat()})
    try:
        upi_qr.share_payment(db, resort, b, actor, intro=intro, sender="BOT")
        return []
    except HTTPException:     # no payment link and no UPI ID set: the team sends the payment details
        return [intro.replace("Pay the amount below to confirm it", "Our team will send you how to pay")]


UPI_CLAIM_HOLD_HOURS = 24      # dates stay held this long while the resort checks a UPI payment the guest reported


def _payable_booking(db: Session, resort: Resort, conv):
    """The guest's booking waiting for payment: a held booking first, then one with a balance due."""
    from app.models_booking import Booking
    from app.services import upi_qr
    b = db.scalar(select(Booking).where(Booking.customer_id == conv.customer_id, Booking.resort_id == resort.id,
                                        Booking.status.in_(upi_qr.PAYABLE))
                  .order_by((Booking.status == "PENDING_PAYMENT").desc(), Booking.id.desc()).limit(1))
    if not b or (b.status != "PENDING_PAYMENT" and (b.amount_due or 0) <= 0):
        return None
    return b


def _payment_screenshot(db: Session, resort: Resort, conv, image: dict) -> list[str] | None:
    """12 Dec 2026: the guest sent a picture. With a booking waiting for payment it is the UPI payment screenshot:
    keep it, read the UPI reference and the amount from it, and record the payment for the resort to check.
    None: not a payment (no booking waiting for payment), so the usual reply applies."""
    import base64
    from app.services import upi_proof
    b = _payable_booking(db, resort, conv)
    if b is None:
        return None
    try:
        if image.get("sim_data") is not None and simulator_enabled():
            content, mime = base64.b64decode(image["sim_data"]), image.get("mime_type") or "image/png"
        else:  # pragma: no cover - the real WhatsApp connection
            content, mime = messaging.whatsapp_sender().download_media(image["id"])
        mime = upi_proof.check_image(content, image.get("mime_type") or mime)
    except Exception as e:   # noqa: BLE001
        return [f"Sorry, I could not open that picture ({e}). Please send the payment screenshot again, or type "
                f"the 12-digit UPI reference number."]
    reading = upi_proof.read(content)
    caption_ref = chatbot.upi_reference((image.get("caption") or "").lower())
    ref = caption_ref or reading.reference
    proof_id = db.execute(text(
        "INSERT INTO resort_app.payment_proofs (resort_id, booking_id, conversation_id, provider_media_id, mime_type, "
        "content, read_reference, read_amount, ocr_text) VALUES (:r, :b, :c, :m, :t, :x, :ref, :amt, :o) RETURNING id"),
        {"r": resort.id, "b": b.id, "c": conv.id, "m": image.get("id"), "t": mime, "x": content, "ref": ref,
         "amt": reading.amount, "o": reading.text[:4000] or None}).scalar()
    messaging.record_consent(db, conv.customer_id, True, "WHATSAPP")    # the confirmation is to come here
    return _payment_claim(db, resort, conv, b, ref, proof_id)


def _upi_reference(db: Session, resort: Resort, conv, ref: str) -> list[str]:
    """The guest typed the UPI reference (after paying by the QR code)."""
    from app.models_payments import Payment
    from app.models_booking import Booking
    dup = db.scalar(select(Payment).where(Payment.is_offline.is_(True), Payment.method == "UPI",
                                          Payment.offline_reference == ref))
    if dup:
        b = db.get(Booking, dup.booking_id)
        state = {"PENDING": "is being checked with our bank account", "SUCCESS": "was verified",
                 "FAILED": "could not be found in our bank account"}.get(dup.status, dup.status.lower())
        return [f"UPI reference {ref} for booking {b.booking_reference} {state}."
                + (" Reply STAFF to talk to our team." if dup.status == "FAILED" else "")]
    b = _payable_booking(db, resort, conv)
    if b is None:
        return [f"Thank you. I could not find a booking of yours waiting for payment, so I have passed UPI reference "
                f"{ref} to our team.", _handover(db, resort, conv, "HUMAN_REQUESTED", send=False)]
    messaging.record_consent(db, conv.customer_id, True, "WHATSAPP")
    return _payment_claim(db, resort, conv, b, ref, None)


def _payment_claim(db: Session, resort: Resort, conv, b, ref: str | None, proof_id: int | None) -> list[str]:
    """Record the guest's UPI payment (reference and/or screenshot) as waiting for verification, keep the dates
    held, tell the guest the confirmation follows after the bank account is checked in business hours, and ask
    the resort's WhatsApp number "payment received?" (payment_check). A second screenshot or the reference sent
    after the screenshot is added to the payment already waiting."""
    from zoneinfo import ZoneInfo
    from app.models_booking import InventoryAllocation
    from app.models_payments import Payment
    from app.services import payment_check, payments, upi_qr
    from app.services.terms_service import fmt_inr
    actor = bot_user_id(db, resort)
    waiting = db.scalar(select(Payment).where(Payment.booking_id == b.id, Payment.is_offline.is_(True),
                                              Payment.method == "UPI", Payment.status == "PENDING")
                        .order_by(Payment.id.desc()).limit(1))
    sp = db.begin_nested()
    try:
        if waiting is not None:
            pay = waiting
            if ref and ref != pay.offline_reference:
                if pay.offline_reference:
                    raise HTTPException(409, f"a payment with UPI reference {pay.offline_reference} is already "
                                             f"waiting to be checked")
                if db.scalar(select(Payment).where(Payment.is_offline.is_(True), Payment.offline_reference == ref,
                                                   Payment.id != pay.id)):
                    raise HTTPException(409, f"UPI reference {ref} is already recorded")
                pay.offline_reference, pay.updated_at = ref, now()
            if proof_id:
                db.execute(text("UPDATE resort_app.payment_proofs SET payment_id = :p WHERE id = :i"),
                           {"p": pay.id, "i": proof_id})
            payment_check.notify(db, resort, pay)
        else:
            link_amount = db.execute(text(
                "SELECT amount FROM resort_app.payment_links WHERE booking_id = :b AND status = 'CREATED' "
                "AND expires_at > now() ORDER BY id DESC LIMIT 1"), {"b": b.id}).scalar()
            amount = link_amount or upi_qr.default_amount(b)      # the amount the QR code asked for
            pay = payments.record_offline(db, resort, b, amount, "UPI", ref, actor, proof_id=proof_id)
        until = None
        if b.status == "PENDING_PAYMENT":
            alloc = db.get(InventoryAllocation, b.inventory_allocation_id)
            keep = now() + timedelta(hours=UPI_CLAIM_HOLD_HOURS)
            if alloc.hold_expires_at < keep:
                alloc.hold_expires_at, alloc.updated_at = keep, now()
            until = alloc.hold_expires_at.astimezone(ZoneInfo(resort.timezone)).strftime("%d %b, %I:%M %p")
        sp.commit()
    except HTTPException as e:
        sp.rollback()
        return [f"Thank you. I could not record this payment for booking {b.booking_reference} ({e.detail}). "
                f"I have passed it to our team.", _handover(db, resort, conv, "HUMAN_REQUESTED", send=False)]
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="payments", entity_id=pay.id,
                action="UPI_PAYMENT_FROM_GUEST", before=None,
                after={"conversation": conv.id, "booking": b.booking_reference, "reference": ref,
                       "screenshot": proof_id, "amount": str(pay.amount)})
    when = ("today, within our business hours" if chatbot.in_staff_hours(db, resort)
            else f"in our next business hours ({chatbot.staff_hours_text(db, resort)})")
    got = (f"UPI reference {pay.offline_reference}" if pay.offline_reference else "your payment screenshot")
    msg = (f"Thank you. We received {got} for {fmt_inr(pay.amount)} on booking {b.booking_reference}. We will check "
           f"our bank account and share your confirmation here {when}.")
    if until:
        msg += f" Your dates stay held until {until}."
    if not pay.offline_reference:
        msg += " If you can, please also send the 12-digit UPI reference number shown in your UPI app."
    return [msg]


def _record_enquiry(db: Session, eid: int, e: dict) -> None:
    quoted = e.get("quoted_total")
    db.execute(text("""
        UPDATE resort_app.enquiries SET requested_check_in = :ci, requested_check_out = :co, adults = :a,
               child_ages = CAST(:ages AS jsonb), room_ids = CAST(:rooms AS jsonb), whole_resort = :w,
               guest_count = NULLIF(COALESCE(:a, 0) + :n, 0), availability_result = :res,
               quoted_total = CAST(:q AS numeric), quoted_at = CASE WHEN CAST(:q AS numeric) IS NULL THEN quoted_at ELSE now() END,
               enquiry_status = CASE WHEN CAST(:q AS numeric) IS NOT NULL AND enquiry_status = 'OPEN' THEN 'QUOTED' ELSE enquiry_status END,
               updated_at = now()
         WHERE id = :id AND (CAST(:ci AS date) IS NULL OR CAST(:co AS date) IS NULL OR CAST(:co AS date) > CAST(:ci AS date))"""),
        {"ci": e.get("check_in"), "co": e.get("check_out"), "a": e.get("adults"),
         "ages": json.dumps(e.get("child_ages") or []), "rooms": json.dumps(e.get("room_ids") or []),
         "w": bool(e.get("whole_resort")), "n": len(e.get("child_ages") or []), "res": e.get("availability_result"),
         "q": quoted, "id": eid})


def _reply(db: Session, resort: Resort, conv, inbound_id: str | None, texts: list[str], *, event: str = "CHATBOT_REPLY",
           user_id: int | None = None) -> None:
    base = inbound_id or uuid.uuid4().hex
    for n, body in enumerate(t for t in texts if t):
        messaging.queue(db, resort_id=resort.id, event_code=event, channel="WHATSAPP", to=conv.wa_contact_e164,
                        body=body, dedupe_key=f"wa:{conv.id}:{base}:{n}", customer_id=conv.customer_id,
                        extra={"sent_by_user_id": user_id} if user_id else None)


def _handover(db: Session, resort: Resort, conv, reason: str | None, send: bool = True) -> str:
    db.execute(text("UPDATE resort_app.whatsapp_conversations SET state = 'HANDOVER_PENDING', handover_reason = :r, "
                    "handover_at = now(), updated_at = now() WHERE id = :i"), {"r": reason, "i": conv.id})
    db.execute(text("UPDATE resort_app.enquiries SET enquiry_status = CASE WHEN enquiry_status IN ('OPEN', 'QUOTED') "
                    "THEN 'FOLLOW_UP' ELSE enquiry_status END, updated_at = now() WHERE id = :e"), {"e": conv.enquiry_id})
    write_audit(db, resort_id=resort.id, actor_user_id=None, entity_name="whatsapp_conversations", entity_id=conv.id,
                action="HANDOVER", before={"state": conv.state}, after={"state": "HANDOVER_PENDING", "reason": reason})
    msg = (chatbot.bot_text(db, resort, "BOT_HANDOVER_IN_HOURS") if chatbot.in_staff_hours(db, resort)
           else chatbot.bot_text(db, resort, "BOT_HANDOVER_OUT_OF_HOURS", staff_hours=chatbot.staff_hours_text(db, resort)))
    if send:
        _reply(db, resort, conv, None, [msg])
    return msg


# ---------------------------------------------------------------- staff inbox

def _get(db: Session, cid: int, lock: bool = False):
    c = db.execute(text("SELECT * FROM resort_app.whatsapp_conversations WHERE id = :i" + (" FOR UPDATE" if lock else "")),
                   {"i": cid}).first()
    if c is None:
        raise HTTPException(404, "Conversation not found")
    return c


def list_conversations(db: Session, resort: Resort, state: str | None, cid: int | None = None) -> list[dict]:
    rows = db.execute(text("""
        SELECT w.id, w.wa_contact_e164 AS mobile, w.state, w.handover_reason, w.handover_at, w.last_inbound_at,
               w.updated_at, w.enquiry_id, c.full_name AS guest, u.display_name AS assigned_to, w.assigned_user_id,
               e.enquiry_status, e.requested_check_in AS check_in, e.requested_check_out AS check_out, e.quoted_total,
               (SELECT message_text FROM resort_app.whatsapp_messages m WHERE m.conversation_id = w.id
                 ORDER BY m.id DESC LIMIT 1) AS last_message,
               w.last_inbound_at > now() - interval '24 hours' AS window_open
          FROM resort_app.whatsapp_conversations w LEFT JOIN resort_app.customers c ON c.id = w.customer_id
          LEFT JOIN resort_app.users u ON u.id = w.assigned_user_id
          LEFT JOIN resort_app.enquiries e ON e.id = w.enquiry_id
         WHERE w.resort_id = :r AND (CAST(:s AS text) IS NULL OR w.state = :s)
           AND (CAST(:cid AS bigint) IS NULL OR w.id = :cid)
         ORDER BY (w.state = 'HANDOVER_PENDING') DESC, w.updated_at DESC LIMIT 200"""),
        {"r": resort.id, "s": state, "cid": cid}).all()
    return [dict(r._mapping) for r in rows]


def conversation(db: Session, resort: Resort, cid: int) -> dict:
    found = list_conversations(db, resort, None, cid)
    if not found:
        raise HTTPException(404, "Conversation not found")
    head = found[0]
    msgs = db.execute(text("""
        SELECT m.id, m.direction, m.sender, m.message_type, m.message_text, m.delivery_status, m.template_name,
               m.received_at AS at, u.display_name AS staff
          FROM resort_app.whatsapp_messages m LEFT JOIN resort_app.users u ON u.id = m.sent_by_user_id
         WHERE m.conversation_id = :c ORDER BY m.id"""), {"c": cid}).all()
    pending = db.execute(text("""
        SELECT n.id, n.status, n.payload->>'body' AS body, n.last_error FROM resort_app.notifications n
         WHERE n.channel = 'WHATSAPP' AND n.status IN ('PENDING', 'FAILED') AND n.dedupe_key LIKE :k ORDER BY n.id"""),
        {"k": f"wa:{cid}:%"}).all()
    consent = messaging.has_whatsapp_consent(db, _get(db, cid).customer_id)
    return {**head, "messages": [dict(m._mapping) for m in msgs], "undelivered": [dict(p._mapping) for p in pending],
            "opted_in": consent, "staff_hours": chatbot.staff_hours_text(db, resort),
            "assignments": [dict(a._mapping) for a in db.execute(text(
                "SELECT a.assigned_at, a.released_at, a.assignment_reason, u.display_name AS assigned_to, "
                "b.display_name AS assigned_by FROM resort_app.enquiry_assignments a JOIN resort_app.users u "
                "ON u.id = a.assigned_user_id LEFT JOIN resort_app.users b ON b.id = a.assigned_by_user_id "
                "WHERE a.enquiry_id = :e ORDER BY a.id"), {"e": head.get("enquiry_id")})]}


def assign(db: Session, resort: Resort, cid: int, user_id: int, actor: int, reason: str | None) -> dict:
    c = _get(db, cid, lock=True)
    if c.state == "CLOSED":
        raise HTTPException(409, "This conversation is closed")
    if not db.execute(text("SELECT 1 FROM resort_app.users WHERE id = :u AND is_active"), {"u": user_id}).first():
        raise HTTPException(422, "Unknown or inactive staff member")
    db.execute(text("UPDATE resort_app.enquiry_assignments SET released_at = now() WHERE enquiry_id = :e "
                    "AND released_at IS NULL"), {"e": c.enquiry_id})
    db.execute(text("INSERT INTO resort_app.enquiry_assignments (enquiry_id, assigned_user_id, assigned_by_user_id, "
                    "assignment_reason) VALUES (:e, :u, :b, :r)"),
               {"e": c.enquiry_id, "u": user_id, "b": actor, "r": reason or c.handover_reason or "Taken by staff"})
    db.execute(text("UPDATE resort_app.whatsapp_conversations SET state = 'WITH_STAFF', assigned_user_id = :u, "
                    "handover_reason = COALESCE(handover_reason, 'STAFF_TAKEOVER'), handover_at = COALESCE(handover_at, now()), "
                    "updated_at = now() WHERE id = :i"), {"u": user_id, "i": cid})
    db.execute(text("UPDATE resort_app.enquiries SET assigned_user_id = :u, updated_at = now() WHERE id = :e"),
               {"u": user_id, "e": c.enquiry_id})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="whatsapp_conversations", entity_id=cid,
                action="ASSIGN", before={"state": c.state, "assigned_user_id": c.assigned_user_id},
                after={"state": "WITH_STAFF", "assigned_user_id": user_id, "reason": reason})
    return conversation(db, resort, cid)


def staff_reply(db: Session, resort: Resort, cid: int, body: str, actor: int) -> dict:
    c = _get(db, cid, lock=True)
    if c.state != "WITH_STAFF":
        raise HTTPException(409, "Take the conversation before replying")
    if c.assigned_user_id != actor:
        raise HTTPException(409, "This conversation is assigned to another staff member")
    if not messaging.window_open(db, resort.id, c.wa_contact_e164):
        raise HTTPException(409, "The 24-hour WhatsApp window has closed: a free-text reply cannot be sent. Send an "
                                 "approved template message instead (for example a payment link).")
    _reply(db, resort, c, None, [body.strip()], event="STAFF_REPLY", user_id=actor)
    db.execute(text("UPDATE resort_app.whatsapp_conversations SET updated_at = now() WHERE id = :i"), {"i": cid})
    return conversation(db, resort, cid)


def set_guest_name(db: Session, resort: Resort, cid: int, name: str, actor: int | None) -> dict:
    """14 Dec 2026: the name the guest's bookings are made in, changed by the guest (NAME ...) or by staff. The
    WhatsApp profile name is only the first guess."""
    name = " ".join((name or "").split())
    if len(name) < 2:
        raise HTTPException(422, "Enter the guest's full name")
    c = _get(db, cid, lock=True)
    before = db.execute(text("SELECT full_name FROM resort_app.customers WHERE id = :c"), {"c": c.customer_id}).scalar()
    db.execute(text("UPDATE resort_app.customers SET full_name = :n, updated_at = now() WHERE id = :c"),
               {"n": name[:160], "c": c.customer_id})
    write_audit(db, resort_id=resort.id, actor_user_id=actor if actor is not None else bot_user_id(db, resort),
                entity_name="customers", entity_id=c.customer_id, action="UPDATE_NAME",
                before={"full_name": before}, after={"full_name": name[:160]})
    return conversation(db, resort, cid)


def set_state(db: Session, resort: Resort, cid: int, state: str, actor: int) -> dict:
    c = _get(db, cid, lock=True)
    if c.state == "CLOSED":
        raise HTTPException(409, "This conversation is already closed")
    db.execute(text("UPDATE resort_app.whatsapp_conversations SET state = CAST(:s AS varchar), updated_at = now(), "
                    "closed_at = CASE WHEN CAST(:s AS varchar) = 'CLOSED' THEN now() ELSE closed_at END, "
                    "bot_context = CASE WHEN CAST(:s AS varchar) = 'BOT' THEN '{}'::jsonb ELSE bot_context END WHERE id = :i"),
               {"s": state, "i": cid})
    db.execute(text("UPDATE resort_app.enquiry_assignments SET released_at = now() WHERE enquiry_id = :e "
                    "AND released_at IS NULL"), {"e": c.enquiry_id})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="whatsapp_conversations", entity_id=cid,
                action="RETURN_TO_BOT" if state == "BOT" else "CLOSE", before={"state": c.state}, after={"state": state})
    return conversation(db, resort, cid)


# ---------------------------------------------------------------- approved content (A12.3)

class ArticleIn(BaseModel):
    topic: str = Field(min_length=2, max_length=120)
    keywords: str = Field(default="", max_length=500)
    approved_answer: str = Field(min_length=5, max_length=2000)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=999)


def _no_price(s: str, what: str) -> None:
    import re
    if re.search(PRICE_WORDS.replace(r"\m", r"\b").replace(r"\M", r"\b"), s, re.IGNORECASE):
        raise HTTPException(422, f"{what} may not contain prices: prices come only from the pricing engine (A12.3)")


def articles(db: Session, resort: Resort) -> list[dict]:
    return [dict(r._mapping) for r in db.execute(text(
        "SELECT a.id, a.topic, a.keywords, a.approved_answer, a.is_active, a.sort_order, a.updated_at, "
        "u.display_name AS approved_by FROM resort_app.chatbot_knowledge_articles a LEFT JOIN resort_app.users u "
        "ON u.id = a.approved_by_user_id WHERE a.resort_id = :r ORDER BY a.sort_order, a.id"), {"r": resort.id})]


def save_article(db: Session, resort: Resort, body: ArticleIn, actor: int, aid: int | None = None) -> dict:
    _no_price(body.approved_answer, "Approved answers")
    vals = {**body.model_dump(), "r": resort.id, "u": actor, "id": aid}
    before = None
    try:
        if aid is None:
            aid = db.execute(text(
                "INSERT INTO resort_app.chatbot_knowledge_articles (resort_id, topic, keywords, approved_answer, is_active, "
                "sort_order, approved_by_user_id) VALUES (:r, :topic, :keywords, :approved_answer, :is_active, "
                ":sort_order, :u) RETURNING id"), vals).scalar()
        else:
            row = db.execute(text("SELECT topic, approved_answer, keywords, is_active FROM resort_app.chatbot_knowledge_articles "
                                  "WHERE id = :id AND resort_id = :r"), vals).first()
            if row is None:
                raise HTTPException(404, "Answer not found")
            before = dict(row._mapping)
            db.execute(text("UPDATE resort_app.chatbot_knowledge_articles SET topic = :topic, keywords = :keywords, "
                            "approved_answer = :approved_answer, is_active = :is_active, sort_order = :sort_order, "
                            "approved_by_user_id = :u, updated_at = now() WHERE id = :id"), vals)
        db.flush()
    except HTTPException:
        raise
    except Exception as exc:
        if "uq_knowledge_topic" in str(exc):
            raise HTTPException(409, "An answer with this topic already exists") from exc
        raise
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="chatbot_knowledge_articles", entity_id=aid,
                action="CREATE" if before is None else "UPDATE", before=before, after=body.model_dump())
    return next(a for a in articles(db, resort) if a["id"] == aid)


class TemplateIn(BaseModel):
    body: str = Field(min_length=5, max_length=2000)
    provider_template_name: str | None = Field(default=None, max_length=120, pattern=r"^[a-z0-9_]+$")
    is_active: bool = True


def templates(db: Session, resort: Resort) -> list[dict]:
    return [dict(r._mapping) for r in db.execute(text(
        "SELECT t.id, t.event_code, t.channel, t.provider_template_name, t.body, t.description, t.is_active, t.updated_at, "
        "u.display_name AS updated_by FROM resort_app.notification_templates t LEFT JOIN resort_app.users u "
        "ON u.id = t.updated_by_user_id WHERE t.resort_id = :r ORDER BY (t.event_code LIKE 'BOT_%') DESC, t.event_code, "
        "t.channel"), {"r": resort.id})]


def save_template(db: Session, resort: Resort, tid: int, body: TemplateIn, actor: int) -> dict:
    row = db.execute(text("SELECT event_code, channel, body, provider_template_name, is_active FROM "
                          "resort_app.notification_templates WHERE id = :i AND resort_id = :r"),
                     {"i": tid, "r": resort.id}).first()
    if row is None:
        raise HTTPException(404, "Template not found")
    if row.event_code.startswith("BOT_"):
        _no_price(body.body, "Chatbot messages")
    elif "{details}" not in body.body:
        raise HTTPException(422, "Keep {details} in the template: it carries the booking's dates and amounts")
    unknown = set(messaging.PLACEHOLDER.findall(body.body)) - ALLOWED_VALUES.get(row.event_code[:4] == "BOT_", set())
    if unknown:
        raise HTTPException(422, f"Unknown placeholders: {', '.join('{' + u + '}' for u in sorted(unknown))}")
    db.execute(text("UPDATE resort_app.notification_templates SET body = :b, provider_template_name = :p, is_active = :a, "
                    "updated_by_user_id = :u, updated_at = now() WHERE id = :i"),
               {"b": body.body, "p": body.provider_template_name, "a": body.is_active, "u": actor, "i": tid})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="notification_templates", entity_id=tid,
                action="UPDATE", before=dict(row._mapping), after=body.model_dump())
    return next(t for t in templates(db, resort) if t["id"] == tid)


ALLOWED_VALUES = {
    True: {"resort", "staff_hours", "missing"},                                         # BOT_ messages
    False: {"details", "resort", "guest_name", "reference", "check_in", "check_out"},    # booking notifications
}


# ---------------------------------------------------------------- simulator (no Meta account yet)

def simulator_enabled() -> bool:
    return settings.whatsapp_provider in ("simulator", "dummy") and settings.simulators_allowed


def sim_payload(mobile: str, name: str, body: str) -> bytes:
    """A Meta-format webhook body, as WhatsApp would send it for a text message from this number."""
    wa = mobile.lstrip("+")
    return json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "SIM", "changes": [{"field": "messages",
        "value": {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "SIM"},
                  "contacts": [{"wa_id": wa, "profile": {"name": name}}],
                  "messages": [{"from": wa, "id": f"wamid.IN{uuid.uuid4().hex[:20]}", "timestamp": str(int(time.time())),
                                "type": "text", "text": {"body": body}}]}}]}]}).encode()


def sim_form_payload(mobile: str, name: str, data: dict) -> bytes:
    """A Meta-format webhook body for a filled-in booking form (interactive nfm_reply)."""
    wa = mobile.lstrip("+")
    return json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "SIM", "changes": [{"field": "messages",
        "value": {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "SIM"},
                  "contacts": [{"wa_id": wa, "profile": {"name": name}}],
                  "messages": [{"from": wa, "id": f"wamid.IN{uuid.uuid4().hex[:20]}", "timestamp": str(int(time.time())),
                                "type": "interactive", "interactive": {"type": "nfm_reply", "nfm_reply": {
                                    "name": "flow", "body": "Sent",
                                    "response_json": json.dumps({**data, "flow_token": "sim"})}}}]}}]}]}).encode()


def _sim_message(mobile: str, name: str, message: dict) -> bytes:
    wa = mobile.lstrip("+")
    mid = f"wamid.IN{uuid.uuid4().hex[:20]}"
    if message.get("type") == "image":
        message["image"]["id"] = f"media-{mid}"      # the simulated phone shows its own picture by this id
    return json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "SIM", "changes": [{"field": "messages",
        "value": {"messaging_product": "whatsapp", "metadata": {"phone_number_id": "SIM"},
                  "contacts": [{"wa_id": wa, "profile": {"name": name}}],
                  "messages": [{"from": wa, "id": mid, "timestamp": str(int(time.time())), **message}]}}]}]}).encode()


def sim_image_payload(mobile: str, name: str, data_b64: str, mime: str, caption: str | None) -> bytes:
    """12 Dec 2026: a picture from the simulated phone (the payment screenshot). The real webhook carries only a
    media id; the simulator carries the picture itself, read only while the simulator is on."""
    return _sim_message(mobile, name, {"type": "image", "image": {
        "mime_type": mime, "sim_data": data_b64, **({"caption": caption} if caption else {})}})


def sim_button_payload(mobile: str, name: str, button_id: str, title: str) -> bytes:
    """12 Dec 2026: a reply button tapped on the simulated phone (the resort answering the payment check)."""
    return _sim_message(mobile, name, {"type": "interactive", "interactive": {
        "type": "button_reply", "button_reply": {"id": button_id, "title": title}}})


def proof_token(proof_id: int) -> str:
    return hmac.new(settings.whatsapp_app_secret.encode(), f"proof:{proof_id}".encode(), hashlib.sha256).hexdigest()[:32]


def media_token(message_id: int) -> str:
    """The simulated phone opens a PDF with this token (the PDFs hold guests' details)."""
    return hmac.new(settings.whatsapp_app_secret.encode(), f"media:{message_id}".encode(), hashlib.sha256).hexdigest()[:32]


def sim_status_payload(ids: list[str], status: str) -> bytes:
    return json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "SIM", "changes": [{"field": "messages",
        "value": {"messaging_product": "whatsapp", "statuses": [
            {"id": i, "status": status, "timestamp": str(int(time.time()))} for i in ids]}}]}]}).encode()


def sim_thread(db: Session, resort: Resort, mobile: str) -> list[dict]:
    """What the guest's phone shows: every message to and from this number."""
    rows = db.execute(text("""
        SELECT m.id, m.direction, m.sender, m.message_text, m.message_type, m.template_name, m.delivery_status,
               m.provider_message_id, m.received_at AS at,
               (m.message_type = 'image' AND (SELECT n.payload->>'upi_link' FROM resort_app.notifications n
                                              WHERE n.id = m.notification_id) IS NOT NULL) AS has_qr,
               (SELECT n.payload->'document' FROM resort_app.notifications n WHERE n.id = m.notification_id) AS document,
               (SELECT n.payload->'flow' FROM resort_app.notifications n WHERE n.id = m.notification_id) AS flow,
               (SELECT n.payload->'buttons' FROM resort_app.notifications n WHERE n.id = m.notification_id) AS buttons,
               COALESCE((SELECT (n.payload->>'proof_id')::bigint FROM resort_app.notifications n
                          WHERE n.id = m.notification_id),
                        (SELECT f.id FROM resort_app.payment_proofs f
                          WHERE f.provider_media_id = 'media-' || m.provider_message_id)) AS proof_id
          FROM resort_app.whatsapp_messages m JOIN resort_app.whatsapp_conversations w ON w.id = m.conversation_id
         WHERE w.resort_id = :r AND w.wa_contact_e164 = :m
        UNION ALL
        SELECT m.id, m.direction, m.sender, m.message_text, m.message_type, m.template_name, m.delivery_status,
               m.provider_message_id, m.received_at,
               (m.message_type = 'image' AND n.payload->>'upi_link' IS NOT NULL), n.payload->'document', n.payload->'flow',
               n.payload->'buttons', (n.payload->>'proof_id')::bigint
          FROM resort_app.whatsapp_messages m JOIN resort_app.notifications n ON n.id = m.notification_id
         WHERE m.conversation_id IS NULL AND n.payload->>'to' = :m
         ORDER BY 1"""), {"r": resort.id, "m": mobile})
    out = []
    for r in rows:
        d = dict(r._mapping)
        if d.get("document"):
            d["media_token"] = media_token(d["id"])
        if d.get("proof_id"):
            d["proof_token"] = proof_token(d["proof_id"])
        out.append(d)
    return out
