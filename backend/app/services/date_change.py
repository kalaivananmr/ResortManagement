"""Date change of a confirmed booking (A5.6, B8.5), Administrator only.

Decisions applied: only an administrator changes dates (D-17j); fee none / fixed / percent of the
new stay total (D-17a); maximum number of changes and optional cut-off (D-17d/e); nights may change
(D-17f); the new check-in must be within the horizon counted from the BOOKING DATE (D-17g, decided
29 Nov 2026); the current cancellation policy replaces the old one (D-17h); every new night is
priced from the price list as it stood when the booking was made (D-17k); a night with no rate in
that price list is not guessed - the change is blocked with a warning until the administrator enters
a rate for it (D-17l, decided 29 Nov 2026). Money already paid carries over; a higher total becomes
an additional amount due; a lower total is refunded only if the administrator has switched that on
(D-17b/c), never touching the non-refundable advance.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import (AllocationRoom, Booking, BookingAmendment, BookingGuest, BookingPriceLine,
                                BookingStatusHistory, InventoryAllocation)
from app.models_payments import Refund, ScheduleRow
from app.services import inventory, payments
from app.services.audit import write_audit
from app.services.config_service import effective_config
from app.services.pricing import StayRequest, build_quote, money, round_total
from app.services.terms_service import fmt_inr


def now() -> datetime:
    return datetime.now(timezone.utc)


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    import calendar
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _stay_request(db: Session, booking: Booking, ci: date, co: date) -> StayRequest:
    guests = db.scalars(select(BookingGuest).where(BookingGuest.booking_id == booking.id)).all()
    adults = sum(1 for g in guests if g.guest_type == "ADULT" and g.age_years is None)
    ages = [g.age_years for g in guests if g.age_years is not None]
    rooms = [r.room_id for r in db.scalars(select(AllocationRoom).where(
        AllocationRoom.allocation_id == booking.inventory_allocation_id))]
    return StayRequest(check_in=ci, check_out=co, adults=adults, child_ages=ages, room_ids=rooms,
                       whole_resort=booking.whole_resort, discount_rule_id=booking.discount_rule_id,
                       manual_discount_percent=booking.manual_discount_percent,   # D-34: keep the discount
                       manual_discount_flat=booking.manual_discount_flat,
                       existing_rooms=True,                                        # CR-6: keep the booked rooms
                       package=booking.package_code)                               # CR-8: a day outing stays one


def quote(db: Session, resort: Resort, booking: Booking, ci: date, co: date, overrides: dict | None) -> dict:
    """What the change would cost, shown to the administrator before confirming (A5.6)."""
    if booking.package_code == "CORPORATE":     # CR-8: a day outing moves to another single day
        co = ci + timedelta(days=1)
    cfg = effective_config(db, resort.id)
    if booking.status != "CONFIRMED":
        raise HTTPException(409, f"Only a confirmed booking can change dates (status {booking.status})")
    if cfg.max_date_changes is None:
        raise HTTPException(409, "Date changes are switched off until the administrator sets the maximum number")
    if booking.date_change_count >= cfg.max_date_changes:
        raise HTTPException(409, f"This booking has already been changed {booking.date_change_count} time(s); "
                                 f"the maximum is {cfg.max_date_changes}")
    tz = ZoneInfo(resort.timezone)
    if cfg.date_change_cutoff_hours is not None:
        arrive = datetime.combine(booking.check_in, cfg.check_in_time, tz)
        if arrive - now() < timedelta(hours=cfg.date_change_cutoff_hours):
            raise HTTPException(409, f"Dates cannot be changed less than {cfg.date_change_cutoff_hours} hours "
                                     f"before check-in")
    if (ci, co) == (booking.check_in, booking.check_out):
        raise HTTPException(422, "The new dates are the same as the current dates")
    booked_on = booking.created_at.astimezone(tz).date()       # D-17g: from the booking date
    if cfg.date_change_horizon_value:
        limit = (booked_on + timedelta(weeks=cfg.date_change_horizon_value)
                 if cfg.date_change_horizon_unit == "WEEKS" else _add_months(booked_on, cfg.date_change_horizon_value))
        if ci > limit:
            raise HTTPException(422, f"The new check-in must be on or before {limit:%d %b %Y} "
                                     f"({cfg.date_change_horizon_value} {cfg.date_change_horizon_unit.lower()} "
                                     f"from the booking date {booked_on:%d %b %Y})")
    else:
        limit = None
    as_of = booking.price_list_as_of or booking.created_at                 # D-17k: original price list
    q = build_quote(db, resort, _stay_request(db, booking, ci, co), as_of=as_of, override_rates=overrides,
                    collect_missing=True, booking_window=False)
    fee = Decimal(0)
    if cfg.date_change_fee_type == "FIXED":
        fee = money(cfg.date_change_fee_value)
    elif cfg.date_change_fee_type == "PERCENT":
        fee = money(q["total"] * cfg.date_change_fee_value / 100)     # DB-051: % of the new stay total
    from app.services.pricing import service_tax
    fee_tax, fee_tax_detail = service_tax(db, resort.id, cfg, ci, fee)
    new_total = round_total(q["total_before_rounding"] + fee + fee_tax, cfg.rounding_rule)
    paid = booking.amount_paid - booking.amount_refunded
    difference = new_total - booking.total_amount
    due_after = new_total - paid
    refund = retained = Decimal(0)
    if due_after < 0:
        if cfg.refund_lower_date_change_cost:
            refund = min(-due_after, max(Decimal(0), paid - (booking.non_refundable_amount or 0)))
            retained = -due_after - refund
        else:
            retained = -due_after
    own = booking.inventory_allocation_id
    taken = [c for c in inventory.conflicts(db, resort.id, [r["id"] for r in q["rooms"]], ci, co)
             if c["allocation_id"] != own]
    policy = payments.current_policy(db, resort.id)
    from app.models_booking import current_lines_filter
    food_total = sum((ln.line_total + ln.tax_amount for ln in db.scalars(select(BookingPriceLine).where(
        current_lines_filter(booking.id))) if ln.line_type == "FOOD"), Decimal(0))
    return {"reference": booking.booking_reference, "food_removed": food_total, "old": {"check_in": booking.check_in, "check_out": booking.check_out,
                                                          "total": booking.total_amount},
            "new": {"check_in": ci, "check_out": co, "nights": q["nights"]},
            "price_list_as_of": as_of, "lines": q["lines"], "subtotal": q["subtotal"], "tax_total": q["tax_total"],
            "stay_total": q["total"], "fee": fee, "fee_tax": fee_tax, "fee_tax_detail": fee_tax_detail,
            "fee_type": cfg.date_change_fee_type, "new_total": new_total,
            "amount_paid": paid, "difference": difference, "amount_due_after": max(due_after, Decimal(0)),
            "refund": refund, "retained": retained, "refund_lower_cost": cfg.refund_lower_date_change_cost,
            "missing_rates": q["missing_rates"], "available": not taken,
            "unavailable": sorted({c["booking_reference"] or "date block" for c in taken}),
            "changes_used": booking.date_change_count, "changes_allowed": cfg.max_date_changes,
            "horizon_limit": limit, "booked_on": booked_on,
            "new_policy": policy, "policy_changed": policy["id"] != booking.cancellation_policy_id,
            "_quote": q, "_cfg": cfg}


def apply(db: Session, resort: Resort, booking: Booking, ci: date, co: date, overrides: dict | None,
          requested_via: str, policy_accepted: bool, actor: int) -> dict:
    booking = db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update().execution_options(populate_existing=True))
    if booking.package_code == "CORPORATE":
        co = ci + timedelta(days=1)
    qt = quote(db, resort, booking, ci, co, overrides)
    if qt["missing_rates"]:
        nights = ", ".join(f"{m['room']} on {m['date']}" for m in qt["missing_rates"])
        raise HTTPException(422, {"message": f"No price was set in the original price list for {nights}. "
                                             "Enter a price for each of these nights to continue (D-17l).",
                                  "missing_rates": qt["missing_rates"]})
    if not policy_accepted:
        raise HTTPException(422, "The guest must be shown and accept the current cancellation policy (D-17h)")
    q, cfg = qt["_quote"], qt["_cfg"]
    old_alloc = db.get(InventoryAllocation, booking.inventory_allocation_id)
    old = {"check_in": str(booking.check_in), "check_out": str(booking.check_out), "total": str(booking.total_amount),
           "allocation_id": old_alloc.id, "policy_id": booking.cancellation_policy_id}
    room_ids = [r["id"] for r in q["rooms"]]
    sp = db.begin_nested()
    try:
        # B8.5 step 4: release the old dates and secure the new ones in one step; if the new dates are
        # taken, everything rolls back and the booking keeps its old dates (DB-020, A16-24).
        old_alloc.status, old_alloc.updated_at = "RELEASED", now()
        db.flush()
        new_alloc = InventoryAllocation(resort_id=resort.id, stay_dates=inventory.stay_range(ci, co),
                                        status="CONFIRMED", allocation_kind="BOOKING", created_by_user_id=actor,
                                        customer_id=booking.customer_id, created_at=now(), updated_at=now())
        inventory.insert_allocation(db, new_alloc, room_ids, "date change")
        sp.commit()
    except (HTTPException, IntegrityError):
        sp.rollback()
        db.refresh(old_alloc)
        raise HTTPException(409, "The new dates are not available. The booking keeps its current dates.")
    lower_refunded = cfg.refund_lower_date_change_cost if qt["difference"] < 0 else None
    am = BookingAmendment(booking_id=booking.id, amendment_type="DATES", old_values=old,
                          new_values={"check_in": str(ci), "check_out": str(co), "total": str(qt["new_total"]),
                                      "fee": str(qt["fee"]), "retained": str(qt["retained"]),
                                      "refund": str(qt["refund"]), "policy_id": qt["new_policy"]["id"],
                                      "overrides": {k: str(v) for k, v in (overrides or {}).items()},
                                      "price_list_as_of": str(qt["price_list_as_of"]),
                                      "policy_accepted_by_guest": True},
                          old_allocation_id=old_alloc.id, new_allocation_id=new_alloc.id,
                          price_difference=qt["difference"], fee_amount=qt["fee"], lower_cost_refunded=lower_refunded,
                          old_cancellation_policy_id=booking.cancellation_policy_id,
                          new_cancellation_policy_id=qt["new_policy"]["id"], rate_basis=cfg.date_change_rate_basis,
                          requested_via=requested_via, performed_by_user_id=actor, created_at=now())
    db.add(am)
    db.flush()
    for ln in q["lines"]:
        db.add(BookingPriceLine(booking_id=booking.id, service_date=ln["service_date"], line_type=ln["line_type"],
                                description=ln["description"], quantity=ln["quantity"], unit_amount=ln["unit_amount"],
                                tax_amount=ln["tax_amount"], line_total=ln["line_total"], source_rule_id=ln["source_rule_id"],
                                room_id=ln["room_id"], created_at=now(), amendment_id=am.id,
                                discount_amount=ln.get("discount_amount", 0),
                                tax_detail=[{**d, "rate": str(d["rate"]), "amount": str(d["amount"])}
                                            for d in ln["tax_detail"]]))
    if qt["fee"] > 0:
        db.add(BookingPriceLine(booking_id=booking.id, service_date=ci, line_type="DATE_CHANGE_FEE",
                                description=f"Date change fee ({cfg.date_change_fee_type.lower()})", quantity=1,
                                unit_amount=qt["fee"], tax_amount=qt["fee_tax"], line_total=qt["fee"], created_at=now(),
                                amendment_id=am.id, tax_detail=qt["fee_tax_detail"]))
    old_total = booking.total_amount
    from app.services.food import clear_for_date_change
    clear_for_date_change(db, booking, actor)     # meals for the old dates no longer apply; choose meals again
    booking.check_in, booking.check_out, booking.inventory_allocation_id = ci, co, new_alloc.id
    booking.subtotal_amount = q["subtotal"] + qt["fee"]
    booking.discount_amount = q["discount_total"]
    booking.tax_amount = q["tax_total"] + qt["fee_tax"]
    booking.total_amount = qt["new_total"]
    booking.rounding_adjustment = qt["new_total"] - booking.subtotal_amount - booking.tax_amount
    booking.date_change_count += 1
    booking.cancellation_policy_id, booking.cancellation_policy_snapshot = qt["new_policy"]["id"], qt["new_policy"]
    booking.updated_at = now()
    db.add(BookingStatusHistory(booking_id=booking.id, old_status="CONFIRMED", new_status="CONFIRMED",
                                changed_by_user_id=actor, changed_at=now(),
                                change_reason=f"Dates changed from {old['check_in']}–{old['check_out']} to {ci}–{co}"))
    _reschedule(db, resort, cfg, booking, booking.total_amount - old_total)
    if qt["refund"] > 0:   # D-17c switched on: refund the lower cost (approved by the administrator doing the change)
        left = qt["refund"]
        from app.services.cancellation import _refundable_payments
        for p, avail in _refundable_payments(db, booking):
            if left <= 0:
                break
            take = min(avail, left)
            r = Refund(payment_id=p.id, idempotency_key=payments._key("dcr"), amount=take, status="PENDING",
                       refund_type="DATE_CHANGE", approved_by_user_id=actor, created_at=now(), updated_at=now(),
                       reason=f"Lower cost after date change of {booking.booking_reference}")
            db.add(r)
            db.flush()
            payments.execute_refund(db, resort, r, actor)
            left -= take
    db.flush()
    payments.recompute(db, booking, "AMENDMENT", f"amendment:{am.id}", actor)
    payments._notify(db, booking, "DATE_CHANGED",
                     f"{resort.name}: booking {booking.booking_reference} now runs {ci:%d %b %Y} to {co:%d %b %Y}. "
                     f"New total {fmt_inr(booking.total_amount)}; amount due {fmt_inr(booking.amount_due)}. "
                     f"Cancellation policy now: {qt['new_policy']['policy_name']}.",
                     f"New dates for {booking.booking_reference}", f"DATES:{am.id}")
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action="DATE_CHANGE", before=old,
                after={"check_in": ci, "check_out": co, "total": booking.total_amount, "fee": qt["fee"],
                       "difference": qt["difference"], "amendment_id": am.id})
    return {"amendment_id": am.id, "new_total": booking.total_amount, "difference": qt["difference"],
            "fee": qt["fee"], "payment_state": booking.payment_state, "amount_due": booking.amount_due,
            "refund": qt["refund"], "retained": qt["retained"]}


def _reschedule(db: Session, resort: Resort, cfg, booking: Booking, delta: Decimal) -> None:
    """Keep the payment schedule in line with the new total (B8.5 step 7)."""
    rows = db.scalars(select(ScheduleRow).where(ScheduleRow.booking_id == booking.id)).all()
    due = max(payments.balance_due_at(resort, cfg, booking), now() + timedelta(days=1))
    if booking.package_code == "CORPORATE":
        # 23 Dec 2026: a day outing's extra charges are due by the end of the outing day, not the next day
        from zoneinfo import ZoneInfo
        end = datetime.combine(booking.check_in, cfg.corporate_check_out_time or cfg.check_out_time,
                               ZoneInfo(resort.timezone))
        due = max(payments.balance_due_at(resort, cfg, booking), min(due, max(end, now())))
    for r in rows:
        if r.payment_component in ("BALANCE", "ADDITIONAL") and r.status != "PAID":
            r.due_at = due
    if delta > 0:
        db.add(ScheduleRow(booking_id=booking.id, payment_component="ADDITIONAL", due_at=due, amount_due=delta,
                           amount_paid=0, status="PENDING"))
    elif delta < 0:
        cut = -delta
        for r in sorted(rows, key=lambda r: (r.payment_component != "ADDITIONAL", r.payment_component != "BALANCE")):
            if cut <= 0 or r.payment_component in ("ADVANCE",):
                continue
            room = r.amount_due - r.amount_paid
            take = min(room, cut)
            r.amount_due -= take
            cut -= take
    db.flush()


def history(db: Session, booking: Booking) -> list[dict]:
    rows = db.execute(text(
        "SELECT a.id, a.amendment_type, a.old_values, a.new_values, a.price_difference, a.fee_amount, "
        "a.lower_cost_refunded, a.requested_via::text AS via, a.created_at, u.display_name AS by "
        "FROM resort_app.booking_amendments a LEFT JOIN resort_app.users u ON u.id = a.performed_by_user_id "
        "WHERE a.booking_id = :b ORDER BY a.id"), {"b": booking.id})
    return [dict(r._mapping) for r in rows]


def public_quote(qt: dict) -> dict:
    return {k: v for k, v in qt.items() if not k.startswith("_")}

