"""Notification outbox (B8.7), templates (B6.12.10), WhatsApp opt-in and the 24-hour window.

A notification row is written in the SAME transaction as the business change (payment confirmed, link created,
refund...). The dispatcher picks due rows with FOR UPDATE SKIP LOCKED, sends them and marks them SENT;
`dedupe_key` makes every message unique, so a crash between commit and send never loses or doubles a message.

Phase 7 rules:
- Wording comes from `notification_templates` (editable by the administrator, no software release). A template
  body uses {placeholders}; {details} is the event text built by the system (amounts and dates always come from
  the engines, never from the template).
- A business-initiated WhatsApp message needs the customer's recorded opt-in (A12.3). Without it the row is kept
  as SKIPPED_NO_CONSENT and the message falls back to email (D-36: WhatsApp and email) (DB-036).
- Replies to a customer's own message (chatbot / staff) are service messages: allowed only inside the 24-hour
  customer-service window. Outside the window a WhatsApp message must use an approved template (Meta rule).

Providers: `meta` = Meta WhatsApp Cloud API (item 11); `simulator`/`dummy` = nothing leaves the server (the
message is recorded and shown on the WhatsApp simulator page). Email and SMS still use dummy senders.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.services import sms

log = logging.getLogger("messaging")
MAX_ATTEMPTS = 5
WINDOW = timedelta(hours=24)
SERVICE_EVENTS = {"CHATBOT_REPLY", "STAFF_REPLY"}     # answers inside a conversation the customer started
STAFF_EVENTS = {"PAYMENT_CHECK"}      # 12 Dec 2026: to the resort's own WhatsApp number: no guest opt-in applies
PLACEHOLDER = re.compile(r"\{(\w+)\}")


class PermanentFailure(Exception):
    """Do not retry (for example: outside the 24-hour window with no approved template)."""


# ---------------------------------------------------------------- senders

class DummySender:
    def __init__(self, channel: str):
        self.channel = channel
        self.name = "dummy"

    def send(self, to: str, subject: str | None, body: str) -> str:
        msg_id = f"dummy-{uuid.uuid4().hex[:12]}"
        log.warning("DUMMY %s %s to %s: %s%s", self.channel, msg_id, to, f"[{subject}] " if subject else "", body)
        return msg_id


class WhatsAppSimulator:
    """Nothing leaves the server; the message is recorded in whatsapp_messages and shown on the simulator page."""
    name = "simulator"

    def send_text(self, to: str, body: str) -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"

    def send_template(self, to: str, template: str, params: list[str]) -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"

    def send_image(self, to: str, png: bytes, caption: str, filename: str) -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"

    def send_document(self, to: str, pdf: bytes, caption: str, filename: str) -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"

    def send_document_template(self, to: str, template: str, params: list[str], pdf: bytes, filename: str) -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"

    def send_flow(self, to: str, body: str, cta: str, data: dict, token: str) -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"

    def send_buttons(self, to: str, body: str, buttons: list[dict], image: tuple[bytes, str] | None) -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"

    def send_buttons_template(self, to: str, template: str, params: list[str], buttons: list[dict],
                              image: tuple[bytes, str] | None) -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"

    def send_auth_code(self, to: str, template: str, code: str, language: str = "en") -> str:
        return f"wamid.SIM{uuid.uuid4().hex[:20]}"


class MetaCloudSender:  # pragma: no cover - needs the resort's Meta Business account (item 11)
    """Meta WhatsApp Cloud API: POST /{phone-number-id}/messages with the system-user access token."""
    name = "meta"

    def _post(self, payload: dict) -> str:
        url = f"https://graph.facebook.com/{settings.whatsapp_api_version}/{settings.whatsapp_phone_number_id}/messages"
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={
            "Authorization": f"Bearer {settings.whatsapp_access_token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())["messages"][0]["id"]

    def send_text(self, to: str, body: str) -> str:
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "text",
                           "text": {"preview_url": True, "body": body[:4096]}})

    def send_template(self, to: str, template: str, params: list[str]) -> str:
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template",
                           "template": {"name": template, "language": {"code": "en"},
                                        "components": [{"type": "body", "parameters": [
                                            {"type": "text", "text": str(p)[:1000]} for p in params]}]}})

    def _upload(self, content: bytes, filename: str, mime: str) -> str:
        """Upload a file to WhatsApp (POST /{phone-number-id}/media); returns the media id."""
        import httpx
        base = f"https://graph.facebook.com/{settings.whatsapp_api_version}/{settings.whatsapp_phone_number_id}"
        r = httpx.post(f"{base}/media", headers={"Authorization": f"Bearer {settings.whatsapp_access_token}"},
                       data={"messaging_product": "whatsapp", "type": mime},
                       files={"file": (filename, content, mime)}, timeout=30)
        r.raise_for_status()
        return r.json()["id"]

    def send_image(self, to: str, png: bytes, caption: str, filename: str) -> str:
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "image",
                           "image": {"id": self._upload(png, filename, "image/png"), "caption": caption[:1024]}})

    def send_document(self, to: str, pdf: bytes, caption: str, filename: str) -> str:
        """12 Dec 2026: a PDF (rules and regulations, the bill) inside the 24-hour window."""
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "document",
                           "document": {"id": self._upload(pdf, filename, "application/pdf"),
                                        "filename": filename, "caption": caption[:1024]}})

    def send_document_template(self, to: str, template: str, params: list[str], pdf: bytes, filename: str) -> str:
        """Outside the window: an approved template whose header is a document."""
        media = self._upload(pdf, filename, "application/pdf")
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template",
                           "template": {"name": template, "language": {"code": "en"}, "components": [
                               {"type": "header", "parameters": [{"type": "document",
                                                                  "document": {"id": media, "filename": filename}}]},
                               {"type": "body", "parameters": [{"type": "text", "text": str(p)[:1000]}
                                                               for p in params]}]}})

    def send_flow(self, to: str, body: str, cta: str, data: dict, token: str) -> str:
        """12 Dec 2026: the booking form (a published WhatsApp Flow, app/booking_form.flow.json):
        calendars for the dates and boxes for the guests, filled in inside the chat."""
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "interactive",
                           "interactive": {"type": "flow", "body": {"text": body[:1024]}, "action": {
                               "name": "flow", "parameters": {
                                   "flow_message_version": "3", "flow_token": token,
                                   "flow_id": settings.whatsapp_booking_flow_id, "flow_cta": cta[:20],
                                   "flow_action": "navigate",
                                   "flow_action_payload": {"screen": "BOOKING", "data": data}}}}})

    def send_buttons(self, to: str, body: str, buttons: list[dict], image: tuple[bytes, str] | None) -> str:
        """12 Dec 2026: reply buttons (at most 3), with a picture on top (the guest's payment screenshot)."""
        msg: dict = {"type": "button", "body": {"text": body[:1024]}, "action": {"buttons": [
            {"type": "reply", "reply": {"id": b["id"][:256], "title": b["title"][:20]}} for b in buttons[:3]]}}
        if image:
            msg["header"] = {"type": "image", "image": {"id": self._upload(image[0], "payment.jpg", image[1])}}
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "interactive",
                           "interactive": msg})

    def send_buttons_template(self, to: str, template: str, params: list[str], buttons: list[dict],
                              image: tuple[bytes, str] | None) -> str:
        """Outside the window: an approved template with an image header and quick-reply buttons; each button
        carries its payload."""
        comps: list[dict] = []
        if image:
            comps.append({"type": "header", "parameters": [{"type": "image", "image": {
                "id": self._upload(image[0], "payment.jpg", image[1])}}]})
        # template parameters may not hold line breaks
        comps.append({"type": "body", "parameters": [{"type": "text", "text": " | ".join(
            ln for ln in str(p).splitlines() if ln.strip())[:1000]} for p in params]})
        comps += [{"type": "button", "sub_type": "quick_reply", "index": str(i),
                   "parameters": [{"type": "payload", "payload": b["id"]}]} for i, b in enumerate(buttons[:3])]
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template",
                           "template": {"name": template, "language": {"code": "en"}, "components": comps}})

    def send_auth_code(self, to: str, template: str, code: str, language: str = "en") -> str:
        """15 Dec 2026: a one-time password by an approved AUTHENTICATION template (copy-code button). Meta
        allows it at any time (no 24-hour window); the code goes in the body and in the button."""
        return self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template",
                           "template": {"name": template, "language": {"code": language}, "components": [
                               {"type": "body", "parameters": [{"type": "text", "text": code}]},
                               {"type": "button", "sub_type": "url", "index": "0",
                                "parameters": [{"type": "text", "text": code}]}]}})

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        """An image the guest sent (GET /{media-id} gives a short-lived URL; the file needs the same token)."""
        import httpx
        auth = {"Authorization": f"Bearer {settings.whatsapp_access_token}"}
        meta = httpx.get(f"https://graph.facebook.com/{settings.whatsapp_api_version}/{media_id}", headers=auth,
                         timeout=15)
        meta.raise_for_status()
        info = meta.json()
        if int(info.get("file_size") or 0) > 10 * 1024 * 1024:
            raise ValueError("picture larger than 10 MB")
        r = httpx.get(info["url"], headers=auth, timeout=30)
        r.raise_for_status()
        return r.content, info.get("mime_type") or "image/jpeg"


def whatsapp_sender():
    return MetaCloudSender() if settings.whatsapp_provider == "meta" else WhatsAppSimulator()


def sender(channel: str):
    configured = {"EMAIL": settings.email_provider, "SMS": settings.sms_provider}.get(channel, "dummy")
    if configured != "dummy":  # pragma: no cover - email/SMS providers are not chosen yet
        raise RuntimeError(f"{channel} provider '{configured}' is not implemented yet")
    return DummySender(channel)


# ---------------------------------------------------------------- consent (A12.3)

def has_whatsapp_consent(db: Session, customer_id: int | None) -> bool:
    if not customer_id:
        return False
    return bool(db.execute(text(
        "SELECT granted FROM resort_app.customer_consents WHERE customer_id = :c AND consent_type = 'WHATSAPP_OPT_IN' "
        "ORDER BY recorded_at DESC, id DESC LIMIT 1"), {"c": customer_id}).scalar())


def record_consent(db: Session, customer_id: int, granted: bool, channel: str, user_id: int | None = None) -> None:
    """Append-only: the latest row wins. Recorded only when it changes the current state."""
    if has_whatsapp_consent(db, customer_id) == granted and db.execute(text(
            "SELECT 1 FROM resort_app.customer_consents WHERE customer_id = :c AND consent_type = 'WHATSAPP_OPT_IN'"),
            {"c": customer_id}).first():
        return
    db.execute(text("INSERT INTO resort_app.customer_consents (customer_id, consent_type, granted, channel, "
                    "recorded_by_user_id) VALUES (:c, 'WHATSAPP_OPT_IN', :g, CAST(:ch AS resort_app.enquiry_channel), :u)"),
               {"c": customer_id, "g": granted, "ch": channel, "u": user_id})


def window_open(db: Session, resort_id: int, mobile: str | None) -> bool:
    """The 24-hour customer-service window starts at the customer's last message."""
    if not mobile:
        return False
    last = db.execute(text("SELECT max(last_inbound_at) FROM resort_app.whatsapp_conversations "
                           "WHERE resort_id = :r AND wa_contact_e164 = :m"), {"r": resort_id, "m": mobile}).scalar()
    return last is not None and last > datetime.now(timezone.utc) - WINDOW


# ---------------------------------------------------------------- templates (B6.12.10)

def template(db: Session, resort_id: int, event_code: str, channel: str):
    return db.execute(text(
        "SELECT body, provider_template_name FROM resort_app.notification_templates WHERE resort_id = :r "
        "AND event_code = :e AND channel = :c AND language_code = 'en' AND is_active"),
        {"r": resort_id, "e": event_code, "c": channel}).first()


def render(body: str, values: dict) -> tuple[str, list[str]] | None:
    """Fill {placeholders}; None if the template uses a value this event does not have."""
    names = PLACEHOLDER.findall(body)
    if any(values.get(n) is None for n in names):
        return None
    return PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), body), [str(values[n]) for n in names]


def queue(db: Session, *, resort_id: int, event_code: str, channel: str, to: str | None, body: str,
          dedupe_key: str, subject: str | None = None, booking_id: int | None = None,
          customer_id: int | None = None, extra: dict | None = None, values: dict | None = None,
          _fallback_of: int | None = None) -> int | None:
    payload = {"to": to, "subject": subject, "body": body, **(extra or {})}
    t = template(db, resort_id, event_code, channel)
    if t is not None:
        r = render(t.body, {**(values or {}), "details": body})
        if r is not None:
            payload["body"] = r[0]
            if channel == "WHATSAPP" and t.provider_template_name:
                payload["template_name"], payload["template_params"] = t.provider_template_name, r[1]
    status, err = "PENDING", None
    if channel == "WHATSAPP" and event_code not in SERVICE_EVENTS | STAFF_EVENTS and \
            not has_whatsapp_consent(db, customer_id):
        status, err = "SKIPPED_NO_CONSENT", "No WhatsApp opt-in recorded for this customer"
    nid = db.execute(text(
        "INSERT INTO resort_app.notifications (resort_id, booking_id, customer_id, event_code, channel, dedupe_key, "
        "payload, status, last_error, fallback_of_id) VALUES (:r, :b, :c, :e, :ch, :k, CAST(:p AS jsonb), :s, :err, :fb) "
        "ON CONFLICT (dedupe_key) DO NOTHING RETURNING id"),
        {"r": resort_id, "b": booking_id, "c": customer_id, "e": event_code, "ch": channel, "k": dedupe_key,
         "p": json.dumps(payload, default=str), "s": status, "err": err, "fb": _fallback_of}).scalar()
    if nid and status == "SKIPPED_NO_CONSENT":
        email = db.execute(text("SELECT email FROM resort_app.customers WHERE id = :c"), {"c": customer_id}).scalar() \
            if customer_id else None
        if email:   # D-36: fall back to email; the same key with EMAIL is a no-op if email was already queued
            key = dedupe_key[: -len(":WHATSAPP")] + ":EMAIL" if dedupe_key.endswith(":WHATSAPP") else dedupe_key + ":EMAIL"
            queue(db, resort_id=resort_id, event_code=event_code, channel="EMAIL", to=email, body=body,
                  dedupe_key=key, subject=subject or event_code.replace("_", " ").capitalize(), booking_id=booking_id,
                  customer_id=customer_id, extra=extra, values=values, _fallback_of=nid)
    return nid


# ---------------------------------------------------------------- dispatch

def booking_form_available() -> bool:
    """The booking form needs a published WhatsApp Flow with the real connection; the simulator draws its own."""
    return settings.whatsapp_provider != "meta" or bool(settings.whatsapp_booking_flow_id)


def _send_whatsapp(db: Session, resort_id: int, nid: int, event: str, payload: dict) -> str:
    to = payload["to"]
    doc, flow, buttons = payload.get("document"), payload.get("flow"), payload.get("buttons")
    mtype = "text"
    if doc:     # 12 Dec 2026: a PDF (rules and regulations with the confirmation, the bill at check-out)
        from app.services import pdfs
        pdf, filename = pdfs.build(db, doc)
        mtype = "document"
        if window_open(db, resort_id, to):
            mode, msg_id = "TEXT", whatsapp_sender().send_document(to, pdf, payload.get("body", ""), filename)
        elif payload.get("template_name"):
            mode = "TEMPLATE"
            msg_id = whatsapp_sender().send_document_template(to, payload["template_name"],
                                                              payload.get("template_params") or [], pdf, filename)
        else:
            raise PermanentFailure("Outside the 24-hour window and no approved WhatsApp template with a document")
    elif flow:
        if not window_open(db, resort_id, to):
            raise PermanentFailure("The 24-hour WhatsApp window has closed; the booking form cannot be sent")
        mode, mtype = "TEXT", "flow"
        msg_id = whatsapp_sender().send_flow(to, payload.get("body", ""), flow.get("cta", "Booking form"),
                                             flow.get("data") or {}, flow.get("token", ""))
    elif buttons:   # 12 Dec 2026: "payment received? Yes / No" to the resort's number, with the screenshot
        image = None
        if payload.get("proof_id"):
            p = db.execute(text("SELECT content, mime_type FROM resort_app.payment_proofs WHERE id = :i"),
                           {"i": payload["proof_id"]}).first()
            image = (bytes(p.content), p.mime_type) if p else None
        mtype = "buttons"
        if window_open(db, resort_id, to):
            mode, msg_id = "TEXT", whatsapp_sender().send_buttons(to, payload.get("body", ""), buttons, image)
        elif payload.get("template_name"):
            mode = "TEMPLATE"
            msg_id = whatsapp_sender().send_buttons_template(to, payload["template_name"],
                                                             payload.get("template_params") or [], buttons, image)
        else:
            raise PermanentFailure("Outside the 24-hour window and no approved WhatsApp template with buttons")
    elif window_open(db, resort_id, to):
        mode, msg_id = "TEXT", whatsapp_sender().send_text(to, payload.get("body", ""))
    elif event in SERVICE_EVENTS:
        raise PermanentFailure("The 24-hour WhatsApp window has closed; a free-text reply cannot be sent")
    elif payload.get("template_name"):
        mode = "TEMPLATE"
        msg_id = whatsapp_sender().send_template(to, payload["template_name"], payload.get("template_params") or [])
    else:
        raise PermanentFailure("Outside the 24-hour window and no approved WhatsApp template for this message")
    conv = db.execute(text("SELECT id, enquiry_id FROM resort_app.whatsapp_conversations WHERE resort_id = :r AND "
                           "wa_contact_e164 = :m ORDER BY (state <> 'CLOSED') DESC, id DESC LIMIT 1"),
                      {"r": resort_id, "m": to}).first()
    db.execute(text(
        "INSERT INTO resort_app.whatsapp_messages (enquiry_id, conversation_id, provider_message_id, direction, "
        "message_type, message_text, delivery_status, template_name, sender, sent_by_user_id, notification_id) "
        "VALUES (:e, :c, :m, 'OUTBOUND', :t, :x, 'SENT', :tn, :s, :u, :n)"),
        {"e": conv.enquiry_id if conv else None, "c": conv.id if conv else None, "m": msg_id,
         "t": mtype if mtype != "text" else ("template" if mode == "TEMPLATE" else "text"), "x": payload.get("body"),
         "tn": payload.get("template_name") if mode == "TEMPLATE" else None,
         "s": {"CHATBOT_REPLY": "BOT", "STAFF_REPLY": "STAFF"}.get(event, "SYSTEM"),
         "u": payload.get("sent_by_user_id"), "n": nid})
    if doc and doc.get("kind") == "invoice" and doc.get("booking_id"):
        # 12 Dec 2026: the booking shows "Bill sent" once the bill has gone to the guest's WhatsApp
        db.execute(text("UPDATE resort_app.bookings SET bill_sent_at = now() WHERE id = :b AND bill_sent_at IS NULL"),
                   {"b": doc["booking_id"]})
    return msg_id


def dispatch(db: Session, limit: int = 50, channel: str | None = None) -> int:
    """Send due messages. Safe to run on several workers at once."""
    rows = db.execute(text(
        "SELECT id, resort_id, channel, event_code, payload, attempts FROM resort_app.notifications "
        "WHERE status = 'PENDING' AND next_attempt_at <= now() AND (CAST(:ch AS text) IS NULL OR channel = :ch) "
        "ORDER BY id LIMIT :l FOR UPDATE SKIP LOCKED"), {"l": limit, "ch": channel}).all()
    sent = 0
    for nid, resort_id, ch, event, payload, attempts in rows:
        to = payload.get("to")
        try:
            if not to:
                raise PermanentFailure(f"no {ch.lower()} address for this customer")
            if ch == "WHATSAPP":
                msg_id = _send_whatsapp(db, resort_id, nid, event, payload)
            else:
                msg_id = sender(ch).send(to, payload.get("subject"), payload.get("body", ""))
            db.execute(text("UPDATE resort_app.notifications SET status = 'SENT', sent_at = now(), "
                            "attempts = attempts + 1, provider_message_id = :m, last_error = NULL WHERE id = :i"),
                       {"m": msg_id, "i": nid})
            sent += 1
        except Exception as exc:  # retry with backoff, then give up
            n = attempts + 1
            final = isinstance(exc, PermanentFailure) or n >= MAX_ATTEMPTS
            db.execute(text("UPDATE resort_app.notifications SET attempts = :n, last_error = :e, status = :s, "
                            "next_attempt_at = :t WHERE id = :i"),
                       {"n": n, "e": str(exc)[:300], "s": "FAILED" if final else "PENDING",
                        "t": datetime.now(timezone.utc) + timedelta(seconds=30 * 2 ** n), "i": nid})
    return sent


def mark_status(db: Session, provider_message_id: str, status: str, error: str | None = None) -> None:
    """Delivery receipts from the WhatsApp webhook: sent -> delivered -> read (or failed)."""
    st = {"sent": "SENT", "delivered": "DELIVERED", "read": "READ", "failed": "FAILED"}.get(status)
    if st is None:
        return
    order = {"SENT": 1, "DELIVERED": 2, "READ": 3, "FAILED": 4}
    db.execute(text("UPDATE resort_app.whatsapp_messages SET delivery_status = :s, status_updated_at = now() "
                    "WHERE provider_message_id = :m"), {"s": st, "m": provider_message_id})
    cur = db.execute(text("SELECT id, status FROM resort_app.notifications WHERE provider_message_id = :m"),
                     {"m": provider_message_id}).first()
    if cur and order.get(st, 0) > order.get(cur.status, 0):
        db.execute(text("UPDATE resort_app.notifications SET status = :s, last_error = COALESCE(:e, last_error) "
                        "WHERE id = :i"), {"s": st, "e": error, "i": cur.id})


def mask(value: str | None) -> str | None:
    if not value:
        return value
    if "@" in value:
        name, _, dom = value.partition("@")
        return name[:2] + "•••@" + dom
    return sms.mask(value)
