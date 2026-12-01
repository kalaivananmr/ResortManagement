"""Cancellation and refunds (A5.7, A7, B8.4) with the decisions of 28-29 Nov 2026:

* Item 4: tiers are set by the administrator (seeded 100 / 75 / 50 / 25 %). No cancellation once
  the guest has checked in. A cancellation exactly on a tier boundary gets the more generous tier
  (each tier's lower bound is inclusive).
* Item 5: the refund is the tier percentage of the stay charges (rooms and extra guests, before
  tax) plus food in full; taxes, add-ons and gateway fees are not refunded.
* A7.3: the non-refundable advance is never refunded - the refund is capped at the amount paid
  minus the non-refundable amount.
* D-18: when the RESORT cancels, a fully paid booking is refunded by the configured percentage of
  the amount paid; an advance-only booking gets no refund.
* D-29: every refund waits for Administrator approval; a refund spread over several payments takes
  the most recent payment first (proposed order; D-29 order still open).
* A7.6: only employees cancel; the employee sees the refund before confirming and the guest is told
  the refund, the tier and the non-refundable amount.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import (Booking, BookingPriceLine, BookingStatusHistory, InventoryAllocation,
                                current_lines_filter)
from app.models_payments import Payment, PaymentLink, Refund
from app.services import gateway as gw
from app.services import payments
from app.services.audit import write_audit
from app.services.config_service import effective_config
from app.services.pricing import money
from app.services.terms_service import fmt_inr

STAY_LINES = ("ROOM_NIGHT", "WHOLE_RESORT_NIGHT", "EXTRA_ADULT", "EXTRA_CHILD")
FOOD_LINES = ("FOOD",)          # food arrives in Phase 6; refunded in full (item 5)


def now() -> datetime:
    return datetime.now(timezone.utc)


def hours_before_checkin(resort: Resort, cfg, booking: Booking, at: datetime) -> Decimal:
    """A7.6: measured at the time the cancellation is entered, in the resort time zone."""
    arrive = datetime.combine(booking.check_in, cfg.check_in_time, ZoneInfo(resort.timezone))
    return Decimal(str(round((arrive - at).total_seconds() / 3600, 2)))


def pick_tier(tiers: list[dict], hours: Decimal) -> dict | None:
    h = max(hours, Decimal(0))
    for t in sorted(tiers, key=lambda t: -Decimal(t["min_hours"])):
        lo = Decimal(t["min_hours"])
        hi = Decimal(t["max_hours"]) if t["max_hours"] is not None else None
        if h >= lo and (hi is None or h < hi):
            return t
    return None


def _refundable_payments(db: Session, booking: Booking) -> list[tuple[Payment, Decimal]]:
    out = []
    for p in db.scalars(select(Payment).where(Payment.booking_id == booking.id,
                                              Payment.status.in_(("SUCCESS", "PARTIALLY_REFUNDED")))
                        .order_by(Payment.verified_at.desc(), Payment.id.desc())):
        left = payments._refundable_left(db, p)
        if left > 0:
            out.append((p, left))
    return out


def preview(db: Session, resort: Resort, booking: Booking, by: str) -> dict:
    if booking.status in ("CHECKED_IN", "CHECKED_OUT"):
        raise HTTPException(409, "A booking cannot be cancelled once the guest has checked in (item 4)")
    if booking.status not in ("CONFIRMED", "PENDING_PAYMENT"):
        raise HTTPException(409, f"A {booking.status} booking cannot be cancelled")
    cfg = effective_config(db, resort.id)
    at = now()
    hours = hours_before_checkin(resort, cfg, booking, at)
    lines = db.scalars(select(BookingPriceLine).where(current_lines_filter(booking.id))).all()
    stay_value = sum((ln.line_total for ln in lines if ln.line_type in STAY_LINES), Decimal(0))
    food_value = sum((ln.line_total for ln in lines if ln.line_type in FOOD_LINES), Decimal(0))
    paid = booking.amount_paid - booking.amount_refunded
    pending = sum((r.amount for r in db.scalars(select(Refund).join(Payment, Payment.id == Refund.payment_id)
                                                 .where(Payment.booking_id == booking.id,
                                                        Refund.status.in_(("PENDING", "PROCESSING"))))), Decimal(0))
    paid_net = paid - pending
    if booking.status == "PENDING_PAYMENT":
        # B8.9: an unpaid booking is not cancelled under a policy (it has none yet); its hold is released
        # and the booking becomes EXPIRED, so the dates are free again at once.
        if paid > 0:
            raise HTTPException(409, "This booking has a payment but is not confirmed yet; "
                                     "verify or refund the payment first")
        return {"reference": booking.booking_reference, "cancelled_by": by, "hours_before_check_in": hours,
                "tier": None, "refund_percentage": Decimal(0), "stay_charges_before_tax": stay_value,
                "food": food_value, "amount_paid": Decimal(0), "non_refundable": Decimal(0), "refund": Decimal(0),
                "rule": "Not paid yet: cancelling releases the held dates at once and there is nothing to refund",
                "allocation": [], "policy": None, "unpaid": True, "at": at}
    non_refundable = min(booking.non_refundable_amount or Decimal(0), paid_net)
    tier, pct, rule = None, Decimal(0), ""
    if by == "RESORT":
        fully_paid = paid_net >= (booking.total_amount or 0) and paid_net > 0
        pct = cfg.resort_cancel_refund_percent if fully_paid else Decimal(0)
        refund = money(paid_net * pct / 100)
        rule = (f"Resort cancellation (D-18): fully paid booking, {pct}% of the amount paid is refunded"
                if fully_paid else "Resort cancellation (D-18): advance only, no refund")
        non_refundable = paid_net - refund
    else:
        tiers = (booking.cancellation_policy_snapshot or {}).get("tiers") or []
        tier = pick_tier(tiers, hours) if tiers else None
        pct = Decimal(tier["refund_percentage"]) if tier else Decimal(0)
        entitlement = money(stay_value * pct / 100) + food_value
        cap = max(Decimal(0), paid_net - (booking.non_refundable_amount or Decimal(0)))
        refund = min(entitlement, cap)
        rule = (f"Tier {tier['tier']} ({pct}%) applies to the stay charges before tax; food is refunded in full; "
                f"the non-refundable advance is kept" if tier else "No tier applies: no refund")
    alloc, left = [], refund
    for p, avail in _refundable_payments(db, booking):    # most recent payment first (D-29 proposal)
        if left <= 0:
            break
        take = min(avail, left)
        alloc.append({"payment_id": p.id, "kind": p.payment_kind, "method": p.method, "offline": p.is_offline,
                      "amount": take})
        left -= take
    return {"reference": booking.booking_reference, "cancelled_by": by, "hours_before_check_in": hours,
            "tier": tier, "refund_percentage": pct, "stay_charges_before_tax": stay_value, "food": food_value,
            "amount_paid": paid_net, "non_refundable": max(Decimal(0), paid_net - refund), "refund": refund,
            "rule": rule, "allocation": alloc, "policy": (booking.cancellation_policy_snapshot or {}).get("policy_name"),
            "unpaid": False, "at": at}


def _cancel_open_links(db: Session, booking: Booking) -> None:
    for link in db.scalars(select(PaymentLink).where(PaymentLink.booking_id == booking.id,
                                                     PaymentLink.status == "CREATED")):
        link.status = "CANCELLED"
        pay = db.get(Payment, link.payment_id)
        if pay and pay.status == "INITIATED":
            pay.status, pay.failure_reason = "FAILED", "Booking cancelled"
        try:
            gw.gateway().cancel_link(link.provider_link_id)
        except gw.GatewayError:
            pass


def _release_unpaid(db: Session, resort: Resort, booking: Booking, p: dict, by: str, reason: str, actor: int) -> dict:
    """Cancel an unpaid (PENDING_PAYMENT) booking: release the hold so the dates are available again."""
    who = "Resort" if by == "RESORT" else "Guest"
    _cancel_open_links(db, booking)
    payments._release_unpaid_booking(db, booking, f"{who} cancellation before payment: {reason}", actor)
    payments._notify(db, booking, "BOOKING_CANCELLED",
                     f"{resort.name}: booking {booking.booking_reference} ({booking.check_in:%d %b %Y}) has been "
                     f"cancelled before payment and the dates have been released. Nothing was paid, so there is "
                     f"nothing to refund.", f"Booking {booking.booking_reference} cancelled", "CANCELLED")
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action="CANCEL", before={"status": "PENDING_PAYMENT"},
                after={"status": booking.status, "by": by, "reason": reason, "dates_released": True})
    return {**p, "status": booking.status, "refund_ids": []}


def cancel(db: Session, resort: Resort, booking: Booking, by: str, reason: str, actor: int) -> dict:
    booking = db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update().execution_options(populate_existing=True))
    p = preview(db, resort, booking, by)
    if p["unpaid"]:
        return _release_unpaid(db, resort, booking, p, by, reason, actor)
    old = booking.status
    booking.status, booking.cancelled_at, booking.updated_at = "CANCELLED", now(), now()
    booking.cancelled_by = "RESORT" if by == "RESORT" else "STAFF_FOR_CUSTOMER"
    booking.cancellation_reason = reason
    alloc = db.get(InventoryAllocation, booking.inventory_allocation_id)
    if alloc.status in ("HELD", "CONFIRMED"):
        alloc.status, alloc.updated_at = "RELEASED", now()
    db.add(BookingStatusHistory(booking_id=booking.id, old_status=old, new_status="CANCELLED",
                                changed_by_user_id=actor, changed_at=now(),
                                change_reason=f"{'Resort' if by == 'RESORT' else 'Guest'} cancellation: {reason}"))
    _cancel_open_links(db, booking)
    refunds = []
    for a in p["allocation"]:
        r = Refund(payment_id=a["payment_id"], idempotency_key=payments._key("cxl"), amount=a["amount"],
                   status="PENDING", refund_type="CANCELLATION", initiated_by_user_id=actor,
                   reason=f"Cancellation of {booking.booking_reference}: {p['rule']}", created_at=now(), updated_at=now())
        db.add(r)
        refunds.append(r)
    db.flush()
    payments.recompute(db, booking, "CANCELLATION", booking.booking_reference, actor)
    who = "The resort has cancelled" if by == "RESORT" else "We have cancelled"
    payments._notify(db, booking, "BOOKING_CANCELLED",
                     f"{resort.name}: {who} booking {booking.booking_reference} ({booking.check_in:%d %b %Y}). "
                     f"Refund: {fmt_inr(p['refund'])} ({p['rule']}). Non-refundable: {fmt_inr(p['non_refundable'])}. "
                     f"Refunds are paid after approval to the original payment method.",
                     f"Booking {booking.booking_reference} cancelled", "CANCELLED")
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action="CANCEL", before={"status": old},
                after={"status": "CANCELLED", "by": by, "reason": reason, "tier": p["tier"], "refund": p["refund"],
                       "non_refundable": p["non_refundable"]})
    return {**p, "status": "CANCELLED", "refund_ids": [r.id for r in refunds]}
