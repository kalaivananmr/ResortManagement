"""Notification outbox (B8.7) and message senders.

A notification row is written in the SAME transaction as the business change (payment
confirmed, link created, refund...). The dispatcher picks due rows with FOR UPDATE SKIP LOCKED,
sends them and marks them SENT; `dedupe_key` makes every message unique, so a crash between
commit and send never loses or doubles a message (DB-024).

Providers: WhatsApp (Meta Cloud API, Phase 7) and the email service are not set up yet, so DUMMY
senders are used, as for SMS: the message is written to the API log and recorded as SENT with a
`dummy-...` id, and never leaves the server.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.services import sms

log = logging.getLogger("messaging")
MAX_ATTEMPTS = 5


class DummySender:
    def __init__(self, channel: str):
        self.channel = channel
        self.name = "dummy"

    def send(self, to: str, subject: str | None, body: str) -> str:
        msg_id = f"dummy-{uuid.uuid4().hex[:12]}"
        log.warning("DUMMY %s %s to %s: %s%s", self.channel, msg_id, to, f"[{subject}] " if subject else "", body)
        return msg_id


def sender(channel: str):
    configured = {"EMAIL": settings.email_provider, "WHATSAPP": settings.whatsapp_provider,
                  "SMS": settings.sms_provider}.get(channel, "dummy")
    if configured != "dummy":  # pragma: no cover - real providers are added in Phase 7
        raise RuntimeError(f"{channel} provider '{configured}' is not implemented yet")
    return DummySender(channel)


def queue(db: Session, *, resort_id: int, event_code: str, channel: str, to: str | None, body: str,
          dedupe_key: str, subject: str | None = None, booking_id: int | None = None,
          customer_id: int | None = None, extra: dict | None = None) -> None:
    payload = {"to": to, "subject": subject, "body": body, **(extra or {})}
    db.execute(text(
        "INSERT INTO resort_app.notifications (resort_id, booking_id, customer_id, event_code, channel, dedupe_key, "
        "payload) VALUES (:r, :b, :c, :e, :ch, :k, CAST(:p AS jsonb)) ON CONFLICT (dedupe_key) DO NOTHING"),
        {"r": resort_id, "b": booking_id, "c": customer_id, "e": event_code, "ch": channel, "k": dedupe_key,
         "p": json.dumps(payload, default=str)})


def dispatch(db: Session, limit: int = 50) -> int:
    """Send due messages. Safe to run on several workers at once."""
    rows = db.execute(text(
        "SELECT id, channel, payload, attempts FROM resort_app.notifications WHERE status = 'PENDING' "
        "AND next_attempt_at <= now() ORDER BY id LIMIT :l FOR UPDATE SKIP LOCKED"), {"l": limit}).all()
    sent = 0
    for nid, channel, payload, attempts in rows:
        to = payload.get("to")
        try:
            if not to:
                raise ValueError(f"no {channel.lower()} address for this customer")
            msg_id = sender(channel).send(to, payload.get("subject"), payload.get("body", ""))
            db.execute(text("UPDATE resort_app.notifications SET status = 'SENT', sent_at = now(), "
                            "attempts = attempts + 1, provider_message_id = :m, last_error = NULL WHERE id = :i"),
                       {"m": msg_id, "i": nid})
            sent += 1
        except Exception as exc:  # retry with backoff, then give up
            n = attempts + 1
            db.execute(text("UPDATE resort_app.notifications SET attempts = :n, last_error = :e, status = :s, "
                            "next_attempt_at = :t WHERE id = :i"),
                       {"n": n, "e": str(exc)[:300], "s": "FAILED" if n >= MAX_ATTEMPTS else "PENDING",
                        "t": datetime.now(timezone.utc) + timedelta(seconds=30 * 2 ** n), "i": nid})
    return sent


def mask(value: str | None) -> str | None:
    if not value:
        return value
    if "@" in value:
        name, _, dom = value.partition("@")
        return name[:2] + "•••@" + dom
    return sms.mask(value)
