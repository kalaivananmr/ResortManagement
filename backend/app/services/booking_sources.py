"""Booking sources (change request of 18 Dec 2026, release 1.11.0).

The administrator keeps the list of ways a booking reaches the resort: phone call, WhatsApp, walk-in, ECR Villa,
Booking.com, Airbnb, and any other. The staff booking page lists the active sources. Each source says:
- which channel it counts as (VOICE = by phone or another agent, WHATSAPP, WALK_IN), and
- whether the guest is sent a payment link. Without a link (walk-in, an agent or a booking site that takes the
  money itself) staff record the payment on the booking, as for a walk-in (D-39).
A source is retired (made inactive) rather than deleted, so old bookings keep their source.
"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.services.audit import write_audit


class SourceIn(BaseModel):
    source_name: str = Field(min_length=2, max_length=60)
    channel: str = Field(default="VOICE", pattern="^(VOICE|WHATSAPP|WALK_IN)$")
    sends_payment_link: bool = True
    sort_order: int = Field(default=0, ge=0, le=999)
    is_active: bool = True


COLUMNS = "id, source_name, channel::text AS channel, sends_payment_link, sort_order, is_active"


DEFAULTS = (("Phone call", "VOICE", True, 10), ("WhatsApp", "WHATSAPP", True, 20), ("Walk-in", "WALK_IN", False, 30),
            ("ECR Villa", "VOICE", False, 40), ("Booking.com", "VOICE", False, 50), ("Airbnb", "VOICE", False, 60))


def ensure_defaults(db: Session, resort: Resort) -> None:
    """A resort with no sources yet (a new installation) starts with the usual list (as migration 0029 does)."""
    if db.execute(text("SELECT 1 FROM resort_app.booking_sources WHERE resort_id = :r LIMIT 1"), {"r": resort.id}).first():
        return
    for name, channel, link, order in DEFAULTS:
        db.execute(text("INSERT INTO resort_app.booking_sources (resort_id, source_name, channel, sends_payment_link, "
                        "sort_order) VALUES (:r, :n, CAST(:c AS resort_app.enquiry_channel), :l, :o) "
                        "ON CONFLICT DO NOTHING"), {"r": resort.id, "n": name, "c": channel, "l": link, "o": order})
    db.flush()


def list_sources(db: Session, resort: Resort, active_only: bool = False) -> list[dict]:
    ensure_defaults(db, resort)
    return [dict(r._mapping) for r in db.execute(text(
        f"SELECT {COLUMNS} FROM resort_app.booking_sources WHERE resort_id = :r "
        + ("AND is_active " if active_only else "") + "ORDER BY is_active DESC, sort_order, id"), {"r": resort.id})]


def get_source(db: Session, resort: Resort, sid: int) -> dict:
    r = db.execute(text(f"SELECT {COLUMNS} FROM resort_app.booking_sources WHERE id = :i AND resort_id = :r"),
                   {"i": sid, "r": resort.id}).first()
    if r is None:
        raise HTTPException(404, "Booking source not found")
    return dict(r._mapping)


def save_source(db: Session, resort: Resort, body: SourceIn, actor: int, sid: int | None = None) -> dict:
    name = " ".join(body.source_name.split())
    dup = db.execute(text("SELECT id FROM resort_app.booking_sources WHERE resort_id = :r AND lower(source_name) = "
                          "lower(:n) AND (CAST(:i AS bigint) IS NULL OR id <> :i)"),
                     {"r": resort.id, "n": name, "i": sid}).first()
    if dup:
        raise HTTPException(409, f"The booking source {name} already exists")
    vals = {**body.model_dump(), "source_name": name, "r": resort.id, "i": sid}
    before = None
    if sid is None:
        sid = db.execute(text(
            "INSERT INTO resort_app.booking_sources (resort_id, source_name, channel, sends_payment_link, sort_order, "
            "is_active) VALUES (:r, :source_name, CAST(:channel AS resort_app.enquiry_channel), :sends_payment_link, "
            ":sort_order, :is_active) RETURNING id"), vals).scalar()
    else:
        before = {k: str(v) for k, v in get_source(db, resort, sid).items()}
        db.execute(text(
            "UPDATE resort_app.booking_sources SET source_name = :source_name, "
            "channel = CAST(:channel AS resort_app.enquiry_channel), sends_payment_link = :sends_payment_link, "
            "sort_order = :sort_order, is_active = :is_active, updated_at = now() WHERE id = :i"), vals)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="booking_sources", entity_id=sid,
                action="CREATE" if before is None else "UPDATE", before=before,
                after={k: str(v) for k, v in body.model_dump().items()})
    return get_source(db, resort, sid)
