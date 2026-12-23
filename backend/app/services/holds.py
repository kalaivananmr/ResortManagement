"""Booking holds (A5.3, A5.5, A5.10, A5.11, A9, B8.1, B8.8).

A hold reserves rooms for a limited time and creates a PENDING_PAYMENT booking with its
price snapshot. Confirmation needs a verified payment (A5.4), which arrives in Phase 3.
All steps run in one database transaction; the per-room exclusion constraint rejects a
clash with another hold, booking or date block (HTTP 409).
"""
from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import (Booking, BookingGuest, BookingPriceLine, BookingStatusHistory,
                                BookingTermsAcceptance, Customer, InventoryAllocation, Room)
from app.services import inventory, terms_service
from app.services import stay as stay_dates
from app.services.audit import write_audit
from app.services.config_service import effective_config
from app.services.pricing import StayRequest, build_quote

HOLD_DOCUMENTS = ("TERMS", "HOUSE_RULES")
CORPORATE_DOCUMENTS = ("CORPORATE_TERMS", "HOUSE_RULES")   # CR-8: the corporate package has its own terms


@dataclass
class HoldContext:
    channel: str                 # WEB, MOBILE, VOICE, WHATSAPP
    accepted_by: str             # CUSTOMER or STAFF_VERBAL
    actor_user_id: int | None    # staff member creating the booking (A5.5)
    mobile_verified: bool
    ip: str | None = None
    device_id: str | None = None
    idempotency_key: str | None = None


def new_reference() -> str:
    return "LR-" + base64.b32encode(secrets.token_bytes(5)).decode()[:8]


def find_or_create_customer(db: Session, resort: Resort, mobile: str, name: str, email: str | None,
                            verified: bool) -> Customer:
    now = datetime.now(timezone.utc)
    c = db.scalar(select(Customer).where(Customer.resort_id == resort.id, Customer.mobile_e164 == mobile))
    if c is None:
        c = Customer(resort_id=resort.id, full_name=name, mobile_e164=mobile, email=email,
                     created_at=now, updated_at=now)
        db.add(c)
    else:
        c.full_name = name or c.full_name
        c.email = email or c.email
        c.updated_at = now
    if verified and c.mobile_verified_at is None:
        c.mobile_verified_at = now
    db.flush()
    return c


def _abuse_checks(db: Session, cfg, customer: Customer, ctx: HoldContext) -> None:
    """B8.8: database counts are the authority for hold limits (HTTP 429)."""
    now = datetime.now(timezone.utc)
    active = db.scalar(select(func.count()).select_from(InventoryAllocation).where(
        InventoryAllocation.customer_id == customer.id, InventoryAllocation.status == "HELD",
        InventoryAllocation.hold_expires_at > now))
    if active >= cfg.max_active_holds_per_customer:
        raise HTTPException(429, f"You already have {active} active hold(s). Complete or let it expire "
                                 f"before holding other dates (limit {cfg.max_active_holds_per_customer}).")
    if cfg.holds_per_customer_per_day:
        day = db.scalar(select(func.count()).select_from(InventoryAllocation).where(
            InventoryAllocation.customer_id == customer.id,
            InventoryAllocation.created_at > now - timedelta(days=1)))
        if day >= cfg.holds_per_customer_per_day:
            raise HTTPException(429, "Too many holds for this mobile number in the last 24 hours")
    if cfg.holds_per_ip_per_hour and ctx.ip and ctx.accepted_by == "CUSTOMER":
        n = db.scalar(select(func.count()).select_from(InventoryAllocation).where(
            InventoryAllocation.client_ip == ctx.ip,
            InventoryAllocation.created_at > now - timedelta(hours=1)))
        if n >= cfg.holds_per_ip_per_hour:
            raise HTTPException(429, "Too many holds from this network in the last hour")


def create_hold(db: Session, resort: Resort, req: StayRequest, customer: Customer, ctx: HoldContext,
                accept_terms: bool) -> Booking:
    if ctx.idempotency_key:
        existing = db.scalar(select(Booking).where(Booking.idempotency_key == ctx.idempotency_key))
        if existing is not None:
            if existing.customer_id != customer.id:
                raise HTTPException(409, "Idempotency key already used for a different booking")
            return existing
    if ctx.channel in ("WEB", "MOBILE") and customer.mobile_verified_at is None:
        raise HTTPException(403, "Mobile number must be verified by OTP before dates can be held (A5.5)")
    if not accept_terms:
        raise HTTPException(422, "The terms and house rules must be accepted before dates can be held (A5.11)")

    if req.food:   # A8.4: food choices close at the deadline; after it the resort adds meals
        from app.services.food import deadline
        if datetime.now(timezone.utc) > deadline(db, resort, req.check_in):
            raise HTTPException(422, "Food choices for these dates have closed. Book without meals; the resort can "
                                     "add meals for you.")
    inventory.expire_holds(db)  # B8.2: clear stale holds before trying to allocate
    req.customer_mobile = customer.mobile_e164   # CR-4: a code issued for one number works only for that number
    quote = build_quote(db, resort, req)
    cfg = effective_config(db, resort.id)
    _abuse_checks(db, cfg, customer, ctx)

    docs = []
    for dt in (CORPORATE_DOCUMENTS if quote.get("package") == "CORPORATE" else HOLD_DOCUMENTS):
        v = terms_service.current_version(db, resort.id, dt)
        rendered = terms_service.render_for(db, resort, v.content)
        if not rendered["publishable"]:
            raise HTTPException(409, {"message": f"{dt.replace('_', ' ').title()} cannot be shown until every "
                                                 f"placeholder has a value", "missing": rendered["missing"]})
        docs.append((v, rendered["rendered"]))

    now = datetime.now(timezone.utc)
    alloc = InventoryAllocation(
        resort_id=resort.id, stay_dates=inventory.stay_range(req.check_in, req.check_out), status="HELD",
        hold_expires_at=now + timedelta(minutes=cfg.hold_duration_minutes), allocation_kind="BOOKING",
        created_by_user_id=ctx.actor_user_id, customer_id=customer.id, client_ip=ctx.ip, device_id=ctx.device_id,
        created_at=now, updated_at=now)
    inventory.insert_allocation(db, alloc, [r["id"] for r in quote["rooms"]], "hold")

    g = quote["guests"]
    booking = Booking(
        resort_id=resort.id, customer_id=customer.id, inventory_allocation_id=alloc.id,
        booking_reference=new_reference(), check_in=req.check_in, check_out=req.check_out,
        guest_count=g["total"], adult_count=g["adults"], child_count=g["children"], status="PENDING_PAYMENT",
        booking_channel=ctx.channel, currency="INR", created_at=now, updated_at=now,
        idempotency_key=ctx.idempotency_key, created_by_user_id=ctx.actor_user_id,
        subtotal_amount=quote["subtotal"], discount_amount=quote["discount_total"], tax_amount=quote["tax_total"],
        total_amount=quote["total"], non_refundable_amount=quote["non_refundable_amount"], package_code=quote.get("package"),
        payment_state="NOT_PAID", amount_paid=0, amount_refunded=0, amount_due=quote["total"], whole_resort=quote["whole_resort"],
        rounding_adjustment=quote["rounding_adjustment"], price_list_as_of=quote["price_list_as_of"],
        customer_mobile_verified=customer.mobile_verified_at is not None)
    db.add(booking)
    db.flush()
    d = quote.get("discount")
    if d:   # D-34: the discount is part of the price snapshot
        booking.discount_rule_id, booking.discount_code = d.get("rule_id"), d.get("code")
        if d["source"] == "MANUAL":
            booking.manual_discount_percent, booking.manual_discount_reason = d["percent"], req.manual_discount_reason
            booking.manual_discount_flat = d.get("flat")      # 18 Dec 2026: a flat amount is kept as entered
            booking.discount_by_user_id = ctx.actor_user_id
    for guest in quote["guest_list"]:
        db.add(BookingGuest(booking_id=booking.id, guest_type=guest["guest_type"], age_years=guest["age"]))
    for ln in quote["lines"]:
        db.add(BookingPriceLine(
            booking_id=booking.id, service_date=ln["service_date"], line_type=ln["line_type"],
            description=ln["description"], quantity=ln["quantity"], unit_amount=ln["unit_amount"],
            tax_amount=ln["tax_amount"], line_total=ln["line_total"], source_rule_id=ln["source_rule_id"],
            room_id=ln["room_id"], created_at=now, discount_amount=ln.get("discount_amount", 0),
            tax_detail=[{**d, "rate": str(d["rate"]), "amount": str(d["amount"])} for d in ln["tax_detail"]]))
    if req.food:
        from app.services.food import save_selections
        save_selections(db, booking, req.food, ctx.actor_user_id)
    for v, rendered in docs:
        db.add(BookingTermsAcceptance(booking_id=booking.id, terms_version_id=v.id, accepted_via=ctx.channel,
                                      accepted_by=ctx.accepted_by, staff_user_id=ctx.actor_user_id,
                                      rendered_content=rendered, accepted_at=now))
    privacy = terms_service.current_version(db, resort.id, "PRIVACY_NOTICE")
    db.execute(text("INSERT INTO resort_app.customer_consents (customer_id, consent_type, granted, channel, "
                    "notice_version, recorded_by_user_id) VALUES (:c, 'PRIVACY_NOTICE', true, "
                    "CAST(:ch AS resort_app.enquiry_channel), :v, :u)"),
               {"c": customer.id, "ch": ctx.channel, "v": privacy.version_label, "u": ctx.actor_user_id})
    db.add(BookingStatusHistory(booking_id=booking.id, old_status=None, new_status="PENDING_PAYMENT",
                                changed_by_user_id=ctx.actor_user_id, change_reason="Hold created",
                                changed_at=now))
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=ctx.actor_user_id, entity_name="bookings",
                entity_id=booking.booking_reference, action="HOLD_CREATED", before=None,
                after={"check_in": req.check_in, "check_out": req.check_out,
                       "rooms": [r["name"] for r in quote["rooms"]], "guests": g["total"],
                       "total": quote["total"], "channel": ctx.channel, "hold_expires_at": alloc.hold_expires_at,
                       "package": quote.get("package"),
                       "mobile_verified": booking.customer_mobile_verified})
    return booking


# ---------------------------------------------------------------- read model

def booking_view(db: Session, booking: Booking, staff: bool) -> dict:
    alloc = db.get(InventoryAllocation, booking.inventory_allocation_id)
    rooms = db.execute(text("SELECT r.id, r.room_code, r.room_name FROM resort_app.allocation_rooms ar "
                            "JOIN resort_app.rooms r ON r.id = ar.room_id WHERE ar.allocation_id = :a "
                            "ORDER BY r.sort_order, r.id"), {"a": alloc.id}).all()
    from app.models_booking import current_lines_filter
    lines = db.scalars(select(BookingPriceLine).where(current_lines_filter(booking.id))
                       .order_by(BookingPriceLine.service_date, BookingPriceLine.id)).all()
    terms = db.execute(text("SELECT t.document_type, t.version_label, a.accepted_by, a.accepted_via::text, "
                            "a.accepted_at FROM resort_app.booking_terms_acceptance a JOIN resort_app.terms_versions t "
                            "ON t.id = a.terms_version_id WHERE a.booking_id = :b ORDER BY t.document_type"),
                       {"b": booking.id}).all()
    cust = db.get(Customer, booking.customer_id)
    now = datetime.now(timezone.utc)
    held = alloc.status == "HELD" and alloc.hold_expires_at and alloc.hold_expires_at > now
    out = {
        "reference": booking.booking_reference, "status": booking.status, "channel": booking.booking_channel,
        # 23 Dec 2026: a corporate day outing is shown as its one day (stored end date D + 1 is internal)
        "check_in": booking.check_in, "check_out": stay_dates.last_day(booking),
        "nights": stay_dates.nights(booking), "whole_resort": booking.whole_resort,
        "rooms": [{"id": r[0], "code": r[1], "name": r[2]} for r in rooms],
        "guests": {"total": booking.guest_count, "adults": booking.adult_count, "children": booking.child_count},
        "allocation": {"status": alloc.status, "hold_expires_at": alloc.hold_expires_at,
                       "seconds_left": int((alloc.hold_expires_at - now).total_seconds()) if held else 0},
        "price": {"subtotal": booking.subtotal_amount, "tax": booking.tax_amount,
                  "rounding_adjustment": booking.rounding_adjustment, "total": booking.total_amount,
                  "non_refundable": booking.non_refundable_amount, "price_list_as_of": booking.price_list_as_of,
                  "lines": [{"service_date": ln.service_date, "line_type": ln.line_type, "description": ln.description,
                             "quantity": ln.quantity, "unit_amount": ln.unit_amount, "line_total": ln.line_total,
                             "tax_amount": ln.tax_amount, "tax_detail": ln.tax_detail, "room_id": ln.room_id,
                             "discount_amount": ln.discount_amount}
                            for ln in lines],
                  "discount": booking.discount_amount, "discount_code": booking.discount_code,
                  "manual_discount_percent": booking.manual_discount_percent,
                  "manual_discount_reason": booking.manual_discount_reason,
                  "manual_discount_flat": booking.manual_discount_flat},
        "payment": {"state": booking.payment_state, "amount_paid": booking.amount_paid,
                    "amount_due": booking.amount_due,
                    "note": "Online payment is added in Phase 3; the booking is confirmed only after a verified payment."},
        "terms_accepted": [{"document": t[0], "version": t[1], "accepted_by": t[2], "via": t[3], "at": t[4]}
                           for t in terms],
        "created_at": booking.created_at,
        "package": booking.package_code, "outing": outing(db, booking),
        "customer": {"name": cust.full_name, "mobile": cust.mobile_e164 if staff else _mask(cust.mobile_e164)},
    }
    if staff:
        out["customer"]["mobile_verified"] = booking.customer_mobile_verified
        out["created_by_user_id"] = booking.created_by_user_id
        out["history"] = [dict(r._mapping) for r in db.execute(text(
            "SELECT h.old_status::text, h.new_status::text, h.change_reason, h.changed_at, u.display_name AS by "
            "FROM resort_app.booking_status_history h LEFT JOIN resort_app.users u ON u.id = h.changed_by_user_id "
            "WHERE h.booking_id = :b ORDER BY h.id"), {"b": booking.id})]
    return out


def outing(db: Session, booking: Booking) -> dict | None:
    """CR-8: a corporate day outing is shown as one day with the package's times (not check-in / check-out dates)."""
    if booking.package_code != "CORPORATE":
        return None
    cfg = effective_config(db, booking.resort_id, booking.check_in)
    return {"date": booking.check_in, "start": cfg.corporate_check_in_time, "end": cfg.corporate_check_out_time,
            "persons": booking.guest_count}


def _mask(m: str) -> str:
    return m[:3] + "•" * max(0, len(m) - 7) + m[-4:]


def list_bookings(db: Session, resort: Resort, status: str | None, limit: int = 100) -> list[dict]:
    rows = db.execute(text("""
        SELECT b.booking_reference AS reference, b.status::text AS status, b.booking_channel::text AS channel,
               b.check_in, (CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in ELSE b.check_out END) AS check_out, b.guest_count, b.total_amount, b.whole_resort, b.created_at, b.package_code,
               c.full_name AS customer, c.mobile_e164 AS mobile, b.customer_mobile_verified AS mobile_verified,
               a.status::text AS allocation_status, a.hold_expires_at, u.display_name AS created_by,
               b.payment_state::text AS payment_state, b.bill_sent_at,
               (SELECT bs.source_name FROM resort_app.booking_sources bs WHERE bs.id = b.booking_source_id) AS source,
               (CASE WHEN b.whole_resort THEN (SELECT 'Whole ' || lower(rs.property_type) FROM resort_app.resorts rs WHERE rs.id = b.resort_id)
                     ELSE (SELECT string_agg(r.room_name, ', ' ORDER BY r.sort_order, r.id) FROM resort_app.allocation_rooms ar
                     JOIN resort_app.rooms r ON r.id = ar.room_id WHERE ar.allocation_id = a.id) END) AS rooms
          FROM resort_app.bookings b
          JOIN resort_app.customers c ON c.id = b.customer_id
          JOIN resort_app.inventory_allocations a ON a.id = b.inventory_allocation_id
          LEFT JOIN resort_app.users u ON u.id = b.created_by_user_id
         WHERE b.resort_id = :r AND (CAST(:s AS text) IS NULL OR b.status::text = :s)
         ORDER BY b.created_at DESC LIMIT :l"""), {"r": resort.id, "s": status, "l": limit})
    return [dict(r._mapping) for r in rows]


def hold_activity(db: Session, resort: Resort, days: int = 30) -> list[dict]:
    """A5.10: repeated expired holds by the same customer are visible to staff."""
    rows = db.execute(text("""
        SELECT c.full_name AS customer, c.mobile_e164 AS mobile,
               count(*) FILTER (WHERE b.status = 'EXPIRED') AS expired_holds,
               count(*) FILTER (WHERE b.status = 'PENDING_PAYMENT') AS active_holds,
               count(*) AS holds_total, max(b.created_at) AS last_hold_at
          FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id
         WHERE b.resort_id = :r AND b.created_at > now() - make_interval(days => :d)
         GROUP BY c.id ORDER BY expired_holds DESC, last_hold_at DESC"""), {"r": resort.id, "d": days})
    return [dict(r._mapping) for r in rows]


def room_lookup(db: Session, resort: Resort) -> dict[int, Room]:
    return {r.id: r for r in db.scalars(select(Room).where(Room.resort_id == resort.id))}
