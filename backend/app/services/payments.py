"""Payments (A5.4, A6, B8.3, B8.12, B8.13) with the decisions of 28 Nov 2026:

* Item 12: dates are locked for the hold time (30 minutes) or until payment, whichever is
  earlier. A payment that arrives after the hold expired is confirmed if the rooms are still
  free; if someone else has taken them, the money is refunded automatically.
* Item 3: the balance is due a set time before check-in or at check-out; unpaid after the
  deadline the booking's payment state is PENDING_BILL.
* D-26: a balance can be paid offline at the resort by UPI and/or cash (setting); it counts only
  after a second authorised user verifies it.
* D-29: refunds raised by staff need Administrator approval (a different user).

A booking is confirmed ONLY from a verified gateway result (signed webhook, verified checkout
signature, the gateway's authenticated API polled every minute, or reconciliation against the gateway),
never from a browser redirect (A5.4).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Resort
from app.models_booking import Booking, BookingStatusHistory, Customer, InventoryAllocation
from app.models_payments import Payment, PaymentLink, Refund, ScheduleRow
from app.services import gateway as gw
from app.services import messaging
from app.services import stay as stay_dates
from app.services.audit import write_audit
from app.services.config_service import effective_config
from app.services.inventory import ROOM_CONFLICT
from app.services.pricing import money
from app.services.terms_service import fmt_inr

COUNTED = ("SUCCESS", "PARTIALLY_REFUNDED", "REFUNDED", "DISPUTED")
SCHEDULE_ORDER = {"ADVANCE": 0, "FULL": 1, "BALANCE": 2, "ADDITIONAL": 3}


def now() -> datetime:
    return datetime.now(timezone.utc)


def _key(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


# ---------------------------------------------------------------- deadlines and policy

def balance_due_at(resort: Resort, cfg, booking: Booking) -> datetime:
    """Item 3 (decided): before check-in (hours/days) or at check-out. Unset = at check-in."""
    tz = ZoneInfo(resort.timezone)
    corp = booking.package_code == "CORPORATE"   # 23 Dec 2026: a day outing starts and ends on its own day
    arrive = datetime.combine(booking.check_in, (cfg.corporate_check_in_time or cfg.check_in_time) if corp
                              else cfg.check_in_time, tz)
    t, v = cfg.balance_deadline_type, cfg.balance_deadline_value or 0
    if t == "AT_CHECK_OUT":
        if corp:
            return datetime.combine(booking.check_in, cfg.corporate_check_out_time or cfg.check_out_time, tz)
        return datetime.combine(booking.check_out, cfg.check_out_time, tz)
    if t == "HOURS_BEFORE_CHECKIN":
        return arrive - timedelta(hours=v)
    if t == "DAYS_BEFORE_CHECKIN":
        return arrive - timedelta(days=v)
    if t == "IMMEDIATE":
        return now()
    return arrive


def current_policy(db: Session, resort_id: int) -> dict:
    row = db.execute(text(
        "SELECT id, policy_name, effective_from FROM resort_app.cancellation_policies WHERE resort_id = :r "
        "AND is_active AND effective_from <= CURRENT_DATE AND (effective_to IS NULL OR effective_to >= CURRENT_DATE) "
        "ORDER BY effective_from DESC LIMIT 1"), {"r": resort_id}).first()
    if row is None:
        raise HTTPException(409, "No cancellation policy is in force; bookings cannot be confirmed")
    tiers = db.execute(text(
        "SELECT tier_number, min_hours_before_checkin, max_hours_before_checkin, refund_percentage, applies_to "
        "FROM resort_app.cancellation_policy_tiers WHERE policy_id = :p ORDER BY tier_number"), {"p": row[0]}).all()
    return {"id": row[0], "policy_name": row[1], "effective_from": str(row[2]),
            "tiers": [{"tier": t[0], "min_hours": str(t[1]), "max_hours": None if t[2] is None else str(t[2]),
                       "refund_percentage": str(t[3]), "applies_to": t[4]} for t in tiers]}


# ---------------------------------------------------------------- payment state (B8.13)

def recompute(db: Session, booking: Booking, source: str, source_ref: str | None = None,
              actor: int | None = None) -> str:
    """The only code that writes the booking's payment position."""
    pays = db.scalars(select(Payment).where(Payment.booking_id == booking.id)).all()
    paid = sum((p.amount for p in pays if p.status in COUNTED), Decimal(0))
    pay_ids = [p.id for p in pays] or [-1]
    refunds = db.scalars(select(Refund).where(Refund.payment_id.in_(pay_ids))).all()
    refunded = sum((r.amount for r in refunds if r.status == "SUCCESS"), Decimal(0))
    pending_refund = any(r.status in ("PENDING", "PROCESSING") for r in refunds)
    rows = sorted(db.scalars(select(ScheduleRow).where(ScheduleRow.booking_id == booking.id)).all(),
                  key=lambda r: (SCHEDULE_ORDER[r.payment_component], r.id))
    remaining = paid - refunded
    t = now()
    next_due = None
    for r in rows:  # spread the money over the schedule in order
        r.amount_paid = max(Decimal(0), min(remaining, r.amount_due))
        remaining -= r.amount_paid
        if r.amount_paid >= r.amount_due:
            r.status = "PAID"
        else:
            r.status = "OVERDUE" if r.due_at <= t else ("PARTIALLY_PAID" if r.amount_paid > 0 else "PENDING")
            next_due = r.due_at if next_due is None else min(next_due, r.due_at)
    ended = booking.status in ("CANCELLED", "EXPIRED", "NO_SHOW")
    due = Decimal(0) if ended else (booking.total_amount or Decimal(0)) - (paid - refunded)
    if any(p.status == "NEEDS_REVIEW" for p in pays):
        state = "NEEDS_REVIEW"
    elif ended and paid > 0 and (refunded > 0 or pending_refund):
        state = "REFUNDED" if refunded >= paid else ("PARTIALLY_REFUNDED" if refunded > 0 else "REFUND_DUE")
    elif paid == 0:
        state = "NOT_PAID"
    elif due <= 0:
        state = "FULLY_PAID"
    elif next_due is not None and next_due <= t:
        state = "PENDING_BILL"       # item 3 (decided): unpaid after the deadline
    elif any(r.payment_component == "ADDITIONAL" and r.status != "PAID" for r in rows):
        state = "ADDITIONAL_DUE"
    else:
        state = "ADVANCE_PAID"
    old = booking.payment_state
    changed = (old != state or booking.amount_paid != paid or booking.amount_due != max(due, Decimal(0))
               or booking.amount_refunded != refunded)
    booking.amount_paid, booking.amount_refunded = paid, refunded
    booking.amount_due = max(due, Decimal(0))
    booking.next_due_at = next_due if due > 0 else None
    booking.payment_state = state
    if changed:
        booking.payment_state_updated_at = t
        db.execute(text(
            "INSERT INTO resort_app.booking_payment_state_history (booking_id, old_state, new_state, amount_paid, "
            "amount_due, source, source_ref, changed_by_user_id) VALUES (:b, CAST(:o AS resort_app.booking_payment_state), "
            "CAST(:n AS resort_app.booking_payment_state), :p, :d, :s, :r, :u)"),
            {"b": booking.id, "o": old, "n": state, "p": paid, "d": booking.amount_due, "s": source,
             "r": source_ref, "u": actor})
    db.flush()
    return state


def pending_bill_sweep(db: Session) -> int:
    """Hourly job (B8.10): balances past their deadline become PENDING_BILL."""
    ids = db.execute(text(
        "SELECT id FROM resort_app.bookings WHERE status = 'CONFIRMED' AND amount_due > 0 AND next_due_at <= now() "
        "AND payment_state <> 'PENDING_BILL' FOR UPDATE SKIP LOCKED")).scalars().all()
    for bid in ids:
        recompute(db, db.get(Booking, bid), "SCHEDULER", "balance deadline passed")
    return len(ids)


# ---------------------------------------------------------------- notifications

def _notify(db: Session, booking: Booking, event: str, body: str, subject: str, key: str) -> None:
    cust = db.get(Customer, booking.customer_id)
    values = template_values(db, booking, cust)
    for channel, to in (("WHATSAPP", cust.mobile_e164), ("EMAIL", cust.email)):
        if channel == "EMAIL" and not cust.email:
            continue
        messaging.queue(db, resort_id=booking.resort_id, booking_id=booking.id, customer_id=cust.id,
                        event_code=event, channel=channel, to=to, subject=subject, body=body,
                        dedupe_key=f"booking:{booking.id}:{key}:{channel}", values=values)


def template_values(db: Session, booking: Booking, cust: Customer) -> dict:
    """Values a notification template may use besides {details} (B6.12.10)."""
    resort = db.get(Resort, booking.resort_id)
    return {"resort": resort.name, "guest_name": (cust.full_name or "Guest").split()[0] if cust.full_name else "Guest",
            "reference": booking.booking_reference, "check_in": f"{booking.check_in:%d %b %Y}",
            "check_out": f"{stay_dates.last_day(booking):%d %b %Y}"}


# ---------------------------------------------------------------- starting a payment

def _payable(db: Session, resort: Resort, booking: Booking, option: str) -> tuple[str, Decimal, InventoryAllocation]:
    alloc = db.get(InventoryAllocation, booking.inventory_allocation_id)
    cfg = effective_config(db, resort.id)
    if booking.status == "PENDING_PAYMENT":
        if alloc.status != "HELD" or alloc.hold_expires_at <= now():
            raise HTTPException(409, "The hold on these dates has expired. Please start a new booking.")
        if option not in ("ADVANCE", "FULL"):
            raise HTTPException(422, "Choose ADVANCE or FULL for a new booking")
        current_policy(db, resort.id)   # a booking cannot be confirmed without a policy
        from app.services.pricing import advance_for
        # 18 Dec 2026: staff may set a different advance on a booking; it is kept as the non-refundable amount.
        advance = booking.non_refundable_amount if booking.non_refundable_amount else advance_for(cfg, booking.total_amount)
        amount = advance if option == "ADVANCE" else booking.total_amount
        return option, money(amount), alloc
    if booking.status == "CONFIRMED" and booking.amount_due > 0:
        if option not in ("BALANCE", "ADDITIONAL"):
            raise HTTPException(422, "Only the amount due can be paid on a confirmed booking")
        extra = db.scalar(select(ScheduleRow).where(ScheduleRow.booking_id == booking.id,
                                                    ScheduleRow.payment_component == "ADDITIONAL",
                                                    ScheduleRow.status != "PAID"))
        return ("ADDITIONAL" if extra else "BALANCE"), money(booking.amount_due), alloc
    raise HTTPException(409, f"Nothing to pay on this booking (status {booking.status}, due {booking.amount_due})")


def start_online_payment(db: Session, resort: Resort, booking: Booking, option: str, return_url: str) -> dict:
    kind, amount, alloc = _payable(db, resort, booking, option)
    existing = db.scalar(select(Payment).where(
        Payment.booking_id == booking.id, Payment.status == "INITIATED", Payment.is_offline.is_(False),
        Payment.provider_order_id.is_not(None)).order_by(Payment.id.desc()).limit(1))
    g = gw.gateway()
    cust = db.get(Customer, booking.customer_id)
    if existing and existing.payment_kind == kind and existing.amount == amount:
        pay = existing           # retry of the same payment: reuse the order
    else:
        if existing:
            existing.status, existing.failure_reason = "FAILED", "Superseded by a new payment attempt"
            existing.updated_at = now()
        key = _key("pay")
        expires = alloc.hold_expires_at if booking.status == "PENDING_PAYMENT" else None
        order = g.create_order(amount, f"{booking.booking_reference}-{kind}",
                               {"booking_ref": booking.booking_reference, "payment_key": key}, expires)
        pay = Payment(booking_id=booking.id, payment_kind=kind, provider=g.name, provider_order_id=order["id"],
                      idempotency_key=key, amount=amount, currency="INR", status="INITIATED", is_offline=False,
                      provider_order_expires_at=expires, created_at=now(), updated_at=now())
        db.add(pay)
        db.flush()
    checkout = g.checkout(pay.provider_order_id, amount, f"{resort.name} booking {booking.booking_reference}",
                          {"name": cust.full_name, "contact": cust.mobile_e164, "email": cust.email or ""}, return_url)
    return {"payment_id": pay.id, "kind": kind, "amount": amount, "checkout": checkout}


# ---------------------------------------------------------------- payment links (A6.5, B8.12)

def create_link(db: Session, resort: Resort, booking: Booking, *, purpose: str, option: str, via_whatsapp: bool,
                via_email: bool, actor: int, expires_at: datetime | None = None, notify: bool = True) -> PaymentLink:
    """notify=False: the caller sends the link itself (12 Dec 2026: the chatbot sends it with the UPI QR code)."""
    if not (via_whatsapp or via_email):
        raise HTTPException(422, "Send the link by WhatsApp, email or both")
    cust = db.get(Customer, booking.customer_id)
    if via_email and not cust.email:
        raise HTTPException(422, "The guest has no email address; send the link by WhatsApp")
    cfg = effective_config(db, resort.id)
    if cfg.payment_link_validity_minutes is None:
        raise HTTPException(409, "Payment links are switched off until the administrator sets the link validity")
    kind, amount, alloc = _payable(db, resort, booking, option)
    expires_at = expires_at or now() + timedelta(minutes=cfg.payment_link_validity_minutes)
    key = _key("link")
    g = gw.gateway()
    link = g.create_link(amount, expires_at, f"{booking.booking_reference}-{kind}",
                         f"{resort.name} booking {booking.booking_reference}",
                         {"name": cust.full_name, "contact": cust.mobile_e164, **({"email": cust.email} if cust.email else {})},
                         {"booking_ref": booking.booking_reference, "payment_key": key},
                         public_callback(f"/book?ref={booking.booking_reference}"))
    pay = Payment(booking_id=booking.id, payment_kind=kind, provider=g.name, idempotency_key=key, amount=amount,
                  currency="INR", status="INITIATED", is_offline=False, created_at=now(), updated_at=now())
    db.add(pay)
    db.flush()
    pl = PaymentLink(booking_id=booking.id, payment_id=pay.id,
                     purpose="BOOKING" if kind in ("ADVANCE", "FULL") else ("ADDITIONAL" if kind == "ADDITIONAL" else purpose),
                     provider=g.name, provider_link_id=link["id"], short_url=link["short_url"], amount=amount,
                     status="CREATED", sent_via_whatsapp=via_whatsapp, sent_via_email=via_email,
                     created_by_user_id=actor, created_at=now(), expires_at=expires_at)
    db.add(pl)
    db.flush()
    until = expires_at.astimezone(ZoneInfo(resort.timezone)).strftime("%d %b %Y, %I:%M %p")
    body = (f"{resort.name}: please pay {fmt_inr(amount)} for booking {booking.booking_reference} "
            f"({stay_dates.stay_text(booking)}) using this secure link: {link['short_url']} . "
            f"The link and your dates are held until {until}.")
    for channel, on, to in (("WHATSAPP", via_whatsapp, cust.mobile_e164), ("EMAIL", via_email, cust.email)):
        if on and notify:
            messaging.queue(db, resort_id=resort.id, booking_id=booking.id, customer_id=cust.id,
                            event_code="PAYMENT_LINK", channel=channel, to=to, body=body,
                            subject=f"Payment link for booking {booking.booking_reference}",
                            dedupe_key=f"link:{pl.id}:{channel}", values=template_values(db, booking, cust))
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="payment_links", entity_id=pl.id,
                action="CREATE", before=None, after={"booking": booking.booking_reference, "amount": amount,
                                                     "expires_at": expires_at, "whatsapp": via_whatsapp,
                                                     "email": via_email})
    return pl


def _release_unpaid_booking(db: Session, booking: Booking, reason: str, actor: int | None) -> None:
    alloc = db.get(InventoryAllocation, booking.inventory_allocation_id)
    if booking.status == "PENDING_PAYMENT":
        if alloc.status == "HELD":
            alloc.status, alloc.updated_at = ("RELEASED" if actor else "EXPIRED"), now()
        booking.status, booking.updated_at = "EXPIRED", now()
        db.add(BookingStatusHistory(booking_id=booking.id, old_status="PENDING_PAYMENT", new_status="EXPIRED",
                                    changed_by_user_id=actor, change_reason=reason, changed_at=now()))
        db.flush()


def cancel_link(db: Session, resort: Resort, link: PaymentLink, actor: int) -> PaymentLink:
    if link.status != "CREATED":
        raise HTTPException(409, f"The link is already {link.status}")
    link.status = "CANCELLED"
    pay = db.get(Payment, link.payment_id)
    if pay and pay.status == "INITIATED":
        pay.status, pay.failure_reason, pay.updated_at = "FAILED", "Payment link cancelled by staff", now()
    gw.gateway().cancel_link(link.provider_link_id)
    booking = db.get(Booking, link.booking_id)
    if link.purpose == "BOOKING":
        _release_unpaid_booking(db, booking, "Payment link cancelled by staff; dates released", actor)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="payment_links", entity_id=link.id,
                action="CANCEL", before={"status": "CREATED"}, after={"status": "CANCELLED"})
    return link


def expire_links(db: Session) -> int:
    """B8.12: an unpaid link expires with its hold and is cancelled at the gateway."""
    links = db.scalars(select(PaymentLink).where(PaymentLink.status == "CREATED", PaymentLink.expires_at <= now())
                       .with_for_update(skip_locked=True)).all()
    for link in links:
        link.status = "EXPIRED"
        pay = db.get(Payment, link.payment_id)
        if pay and pay.status == "INITIATED":
            pay.status, pay.failure_reason, pay.updated_at = "FAILED", "Payment link expired unpaid", now()
        try:
            gw.gateway().cancel_link(link.provider_link_id)
        except gw.GatewayError:
            pass  # reconciliation catches a payment that still arrives
    return len(links)


# ---------------------------------------------------------------- polling the gateway (outgoing calls only)
#
# Webhooks need the gateway to reach this server from the internet. An installation that is reachable only
# inside the resort's office (for example https://192.168.1.200) never receives them, so every minute the
# server asks the gateway itself about payments that are still open. Each payment found goes through
# apply_gateway_payment, the same idempotent code the webhooks use, so a webhook and a poll reporting the same
# payment give one outcome. The gateway's API is authenticated with the resort's keys: what it reports is a
# verified gateway result (A5.4), unlike a browser redirect.

POLL_LOCK = 742_001                      # pg advisory lock: one worker polls at a time
POLL_LINK_GRACE = timedelta(hours=2)     # keep checking an expired link: it may have been paid just before expiry
POLL_ORDER_WINDOW = timedelta(hours=6)   # online checkout orders are checked this long after they were created
POLL_BATCH = 100


def poll_gateway(db: Session, resort: Resort) -> dict:
    """Ask the gateway about open payment links and checkout orders; record what was paid."""
    if not db.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": POLL_LOCK}).scalar():
        return {"skipped": "another worker is checking"}
    t = now()
    rows = db.execute(text(
        "SELECT p.id, p.provider_order_id, l.provider_link_id FROM resort_app.payments p "
        "LEFT JOIN resort_app.payment_links l ON l.payment_id = p.id "
        "WHERE NOT p.is_offline AND p.status IN ('INITIATED', 'FAILED') AND p.verified_at IS NULL AND ("
        "  (l.provider_link_id IS NOT NULL AND (l.status = 'CREATED' OR (l.status = 'EXPIRED' AND l.expires_at > :lg)))"
        "  OR (l.id IS NULL AND p.provider_order_id IS NOT NULL AND p.created_at > :og)) "
        "ORDER BY p.id LIMIT :n"),
        {"lg": t - POLL_LINK_GRACE, "og": t - POLL_ORDER_WINDOW, "n": POLL_BATCH}).all()
    out = {"checked": 0, "recorded": 0, "errors": 0}
    if not rows:
        return out
    g = gw.gateway()
    for _pid, order_id, link_id in rows:
        try:
            raws = g.link_payments(link_id) if link_id else g.order_payments(order_id)
        except (gw.GatewayError, KeyError, ValueError):
            out["errors"] += 1
            continue
        out["checked"] += 1
        for raw in raws:    # oldest first: a failed attempt, then the successful retry
            if raw.get("status") not in ("captured", "authorized", "failed"):
                continue
            sp = db.begin_nested()
            try:
                res = apply_gateway_payment(db, resort, raw, "SCHEDULER", link_id)
                sp.commit()
            except Exception:   # one bad payment must not stop the others; the next run retries
                sp.rollback()
                out["errors"] += 1
                continue
            if res in ("confirmed", "recorded") or res.startswith("late payment"):
                out["recorded"] += 1
    return out


def public_callback(path: str) -> str | None:
    """Where the gateway sends the guest after paying a link. None when this server is only reachable inside the
    resort's network (a private IP address such as 192.168.1.200): a guest paying from home could not open it,
    so the gateway shows its own "payment successful" page instead."""
    import ipaddress
    from urllib.parse import urlsplit
    host = urlsplit(settings.public_web_url).hostname or ""
    try:
        if ipaddress.ip_address(host).is_private and not ipaddress.ip_address(host).is_loopback:
            return None
    except ValueError:
        pass        # a name, not an IP address: assume it is reachable (a domain, or localhost in development)
    return f"{settings.public_web_url}{path}"


# ---------------------------------------------------------------- confirmation (B8.3)

def _confirm(db: Session, resort: Resort, booking: Booking, alloc: InventoryAllocation, pay: Payment,
             reason: str, actor: int | None) -> None:
    policy = current_policy(db, resort.id)
    old = booking.status
    alloc.status, alloc.updated_at = "CONFIRMED", now()
    db.flush()
    booking.status, booking.confirmed_at, booking.updated_at = "CONFIRMED", now(), now()
    booking.cancellation_policy_id, booking.cancellation_policy_snapshot = policy["id"], policy  # A7.4
    db.add(BookingStatusHistory(booking_id=booking.id, old_status=old, new_status="CONFIRMED",
                                changed_by_user_id=actor, change_reason=reason, changed_at=now()))
    cfg = effective_config(db, resort.id)
    if not db.scalar(select(ScheduleRow).where(ScheduleRow.booking_id == booking.id)):
        if pay.payment_kind == "FULL":
            db.add(ScheduleRow(booking_id=booking.id, payment_component="FULL", due_at=now(),
                               amount_due=booking.total_amount, amount_paid=0, status="PENDING"))
        else:
            db.add(ScheduleRow(booking_id=booking.id, payment_component="ADVANCE", due_at=now(),
                               amount_due=pay.amount, amount_paid=0, status="PENDING"))
            rest = booking.total_amount - pay.amount
            if rest > 0:
                db.add(ScheduleRow(booking_id=booking.id, payment_component="BALANCE",
                                   due_at=balance_due_at(resort, cfg, booking), amount_due=rest, amount_paid=0,
                                   status="PENDING"))
    db.flush()
    if booking.package_code == "CORPORATE":
        _confirm_corporate(db, resort, booking)
    else:
        _notify(db, booking, "BOOKING_CONFIRMED",
                f"{resort.name}: booking {booking.booking_reference} is confirmed for {booking.check_in:%d %b %Y} to "
                f"{booking.check_out:%d %b %Y}. Total {fmt_inr(booking.total_amount)}.",
                f"Booking {booking.booking_reference} confirmed", "CONFIRMED")
    send_rules(db, resort, booking)


def send_rules(db: Session, resort: Resort, booking: Booking) -> int | None:
    """12 Dec 2026: with the confirmation, the rules and regulations the guest accepted go to the guest's WhatsApp
    as a PDF (same outbox, opt-in and 24-hour-window rules as every booking message)."""
    cust = db.get(Customer, booking.customer_id)
    if not cust or not cust.mobile_e164:
        return None
    when = stay_dates.stay_text(booking)
    return messaging.queue(
        db, resort_id=resort.id, booking_id=booking.id, customer_id=cust.id, event_code="BOOKING_RULES",
        channel="WHATSAPP", to=cust.mobile_e164, subject=f"Rules and regulations - booking {booking.booking_reference}",
        body=f"{resort.name}: rules and regulations for your booking {booking.booking_reference} ({when}). "
             f"Please read them before you arrive.",
        dedupe_key=f"booking:{booking.id}:RULES:WHATSAPP", values=template_values(db, booking, cust),
        extra={"document": {"kind": "rules", "booking_id": booking.id}})


def _confirm_corporate(db: Session, resort: Resort, booking: Booking) -> None:
    """CR-8: a corporate day outing is confirmed as one day with the package times, and the corporate terms the
    guest accepted are sent automatically on WhatsApp and email (same outbox, consent and fall-back rules)."""
    from app.services.holds import outing
    from app.services.terms_service import fmt_time
    o = outing(db, booking)
    _notify(db, booking, "BOOKING_CONFIRMED",
            f"{resort.name}: corporate day outing {booking.booking_reference} is confirmed for "
            f"{booking.check_in:%d %b %Y}, {fmt_time(o['start'])} to {fmt_time(o['end'])}, for {o['persons']} persons. "
            f"Total {fmt_inr(booking.total_amount)}.",
            f"Corporate outing {booking.booking_reference} confirmed", "CONFIRMED")
    terms = db.execute(text(
        "SELECT a.rendered_content FROM resort_app.booking_terms_acceptance a JOIN resort_app.terms_versions t "
        "ON t.id = a.terms_version_id WHERE a.booking_id = :b AND t.document_type = 'CORPORATE_TERMS' "
        "ORDER BY a.id DESC LIMIT 1"), {"b": booking.id}).scalar()
    if terms:
        _notify(db, booking, "CORPORATE_TERMS",
                f"{resort.name} - booking {booking.booking_reference}\n\n{terms}",
                f"Corporate package terms - booking {booking.booking_reference}", "CORPORATE_TERMS")


def _redact(p: dict) -> dict:
    keep = ("id", "order_id", "amount", "currency", "status", "method", "captured", "created_at", "error_description")
    return {k: p.get(k) for k in keep}


def _find_payment(db: Session, gp: dict, link_id: str | None) -> Payment | None:
    q = select(Payment).with_for_update().execution_options(populate_existing=True)
    for cond in ((Payment.provider_payment_id == gp["id"]),
                 (Payment.provider_order_id == gp.get("order_id")) if gp.get("order_id") else None,
                 (Payment.idempotency_key == (gp.get("notes") or {}).get("payment_key"))
                 if (gp.get("notes") or {}).get("payment_key") else None):
        if cond is not None:
            p = db.scalar(q.where(cond).order_by(Payment.id.desc()).limit(1))
            if p:
                return p
    if link_id:
        pl = db.scalar(select(PaymentLink).where(PaymentLink.provider_link_id == link_id))
        if pl and pl.payment_id:
            return db.scalar(q.where(Payment.id == pl.payment_id))
    return None


def apply_gateway_payment(db: Session, resort: Resort, raw: dict, source: str, link_id: str | None = None,
                          actor: int | None = None) -> str:
    """Record a payment reported by the gateway. Idempotent: the same gateway payment twice
    gives one outcome (DB-006)."""
    gp = {"id": raw["id"], "order_id": raw.get("order_id"), "amount": gw.rupees(raw["amount"]),
          "status": raw["status"], "method": gw.METHODS.get(raw.get("method"), "OTHER"), "notes": raw.get("notes") or {},
          "error": raw.get("error_description")}
    pay = _find_payment(db, gp, link_id)
    if pay is None:
        return "unmatched"
    if pay.provider_payment_id == gp["id"] and pay.status != "INITIATED":
        return "duplicate"
    if gp["status"] in ("failed",):
        if pay.status == "INITIATED":
            pay.status, pay.failure_reason, pay.updated_at = "FAILED", (gp["error"] or "failed")[:200], now()
            pay.provider_payment_id = gp["id"]
        return "failed"
    if gp["status"] not in ("captured", "authorized"):
        return f"ignored status {gp['status']}"
    if pay.status not in ("INITIATED", "FAILED"):
        # A second, different gateway payment for an already-settled order: list it for Accounts.
        _recon(db, pay, None, gp["id"], "STATUS_MISMATCH", "Second gateway payment for the same order")
        return "listed for review"
    booking = db.scalar(select(Booking).where(Booking.id == pay.booking_id).with_for_update().execution_options(populate_existing=True))
    alloc = db.scalar(select(InventoryAllocation).where(InventoryAllocation.id == booking.inventory_allocation_id)
                      .with_for_update().execution_options(populate_existing=True))
    pay.provider_payment_id, pay.method = gp["id"], gp["method"]
    pay.gateway_payload, pay.updated_at = _redact(raw), now()
    if gp["amount"] != pay.amount:
        pay.status = "NEEDS_REVIEW"
        _recon(db, pay, None, gp["id"], "AMOUNT_MISMATCH",
               f"Gateway amount {gp['amount']} differs from expected {pay.amount}")
        recompute(db, booking, source, gp["id"], actor)
        return "amount mismatch: needs review"
    pay.status, pay.verified_at = "SUCCESS", now()
    link = db.scalar(select(PaymentLink).where(PaymentLink.payment_id == pay.id))
    if link and link.status in ("CREATED", "EXPIRED", "CANCELLED"):
        link.status = "PAID"
    outcome = "recorded"
    if booking.status == "PENDING_PAYMENT":
        late = alloc.hold_expires_at is not None and alloc.hold_expires_at <= now()
        _confirm(db, resort, booking, alloc, pay,
                 "Payment verified" + (" (after the hold time; the dates were still free)" if late else ""), actor)
        outcome = "confirmed"
    elif booking.status == "EXPIRED":
        outcome = _late_payment(db, resort, booking, alloc, pay, actor)
    db.flush()
    recompute(db, booking, source, gp["id"], actor)
    _notify(db, booking, "PAYMENT_RECEIVED",
            f"{resort.name}: we received {fmt_inr(pay.amount)} for booking {booking.booking_reference}. "
            f"Receipt RCPT/{pay.id:06d}. Amount still due: {fmt_inr(booking.amount_due)}.",
            f"Receipt for booking {booking.booking_reference}", f"PAYMENT:{pay.id}")
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="payments", entity_id=pay.id,
                action=f"VERIFIED_{source}", before=None,
                after={"booking": booking.booking_reference, "amount": pay.amount, "outcome": outcome,
                       "provider_payment_id": gp["id"]})
    return outcome


def _late_payment(db: Session, resort: Resort, booking: Booking, alloc: InventoryAllocation, pay: Payment,
                  actor: int | None) -> str:
    """Item 12 (decided 28 Nov 2026): payment after the hold expired. Rooms still free -> confirm;
    rooms taken -> refund automatically."""
    sp = db.begin_nested()
    try:
        _confirm(db, resort, booking, alloc, pay, "Payment received after the hold expired; the dates were still free",
                 actor)
        sp.commit()
        _recon(db, pay, None, pay.provider_payment_id, "LATE_SUCCESS",
               "Late payment: the dates were still free, booking confirmed automatically", status="RESOLVED")
        return "late payment: confirmed"
    except IntegrityError as exc:
        sp.rollback()
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != ROOM_CONFLICT:
            raise
    db.refresh(booking)
    db.refresh(alloc)
    refund = Refund(payment_id=pay.id, idempotency_key=_key("rfnd"), amount=pay.amount, status="PENDING",
                    reason="Payment arrived after the hold expired and the dates were taken (automatic refund)",
                    refund_type="LATE_PAYMENT", created_at=now(), updated_at=now())
    db.add(refund)
    db.flush()
    execute_refund(db, resort, refund, actor=None)
    _recon(db, pay, refund.id, pay.provider_payment_id, "LATE_SUCCESS",
           "Late payment: dates already taken, refunded automatically", status="RESOLVED")
    _notify(db, booking, "LATE_PAYMENT_REFUND",
            f"{resort.name}: your payment of {fmt_inr(pay.amount)} for {booking.booking_reference} arrived after the "
            f"hold on the dates had ended and the dates were booked by someone else. The full amount is being "
            f"refunded to your original payment method.", f"Refund for {booking.booking_reference}", f"LATE:{pay.id}")
    return "late payment: dates taken, refunded automatically"


def _recon(db: Session, pay: Payment | None, refund_id: int | None, ref: str | None, kind: str, note: str,
           status: str = "OPEN", day=None) -> None:
    db.execute(text(
        "INSERT INTO resort_app.payment_reconciliation_items (settlement_date, payment_id, refund_id, provider_reference, "
        "mismatch_type, status, resolution_notes) VALUES (:d, :p, :r, :ref, :k, :s, :n) ON CONFLICT DO NOTHING"),
        {"d": day or now().date(), "p": pay.id if pay else None, "r": refund_id, "ref": ref, "k": kind,
         "s": status, "n": note})


# ---------------------------------------------------------------- webhooks

def handle_webhook(db: Session, resort: Resort, body: bytes, signature: str | None, event_id: str | None) -> dict:
    valid = gw.verify_webhook(body, signature)
    try:
        evt = json.loads(body)
    except ValueError:
        evt = {}
    etype = evt.get("event", "unknown")
    event_id = event_id or f"noid-{gw.sign(body, 'x')[:24]}"
    if not valid:
        # DB-026: rejected and alerted (audit entry + log); the event is recorded for investigation.
        db.execute(text("INSERT INTO resort_app.payment_webhook_events (provider, event_id, event_type, signature_valid, "
                        "outcome) VALUES ('razorpay', :e, :t, false, 'rejected: invalid signature') "
                        "ON CONFLICT DO NOTHING"), {"e": event_id, "t": etype[:60]})
        write_audit(db, resort_id=resort.id, actor_user_id=None, entity_name="payment_webhook", entity_id=event_id,
                    action="SIGNATURE_INVALID", before=None, after={"event": etype})
        db.commit()
        raise HTTPException(400, "Invalid webhook signature")
    inserted = db.execute(text(
        "INSERT INTO resort_app.payment_webhook_events (provider, event_id, event_type, signature_valid, payload) "
        "VALUES ('razorpay', :e, :t, true, CAST(:p AS jsonb)) ON CONFLICT (provider, event_id) DO NOTHING RETURNING id"),
        {"e": event_id, "t": etype[:60], "p": json.dumps({"event": etype, "contains": evt.get("contains")})}).scalar()
    if inserted is None:
        return {"status": "duplicate event ignored"}     # DB-025
    payload = evt.get("payload", {})
    outcome = "ignored"
    if etype in ("payment.captured", "payment.authorized", "payment.failed", "payment_link.paid", "order.paid"):
        p = payload.get("payment", {}).get("entity")
        link_id = payload.get("payment_link", {}).get("entity", {}).get("id")
        if p:
            outcome = apply_gateway_payment(db, resort, p, "PAYMENT", link_id)
    elif etype in ("refund.processed", "refund.failed"):
        r = payload.get("refund", {}).get("entity", {})
        outcome = refund_update(db, resort, r.get("id"), "SUCCESS" if etype == "refund.processed" else "FAILED")
    elif etype == "payment.dispute.created":
        outcome = record_dispute(db, resort, payload.get("dispute", {}).get("entity", {}))
    db.execute(text("UPDATE resort_app.payment_webhook_events SET outcome = :o WHERE id = :i"),
               {"o": outcome[:200], "i": inserted})
    return {"status": "processed", "event": etype, "outcome": outcome}


def record_dispute(db: Session, resort: Resort, d: dict) -> str:
    pay = db.scalar(select(Payment).where(Payment.provider_payment_id == d.get("payment_id")).with_for_update().execution_options(populate_existing=True))
    if pay is None:
        return "dispute for unknown payment"
    db.execute(text("INSERT INTO resort_app.payment_disputes (payment_id, provider_dispute_id, amount, status) "
                    "VALUES (:p, :d, :a, 'OPEN') ON CONFLICT (provider_dispute_id) DO NOTHING"),
               {"p": pay.id, "d": d.get("id"), "a": gw.rupees(d.get("amount", 0))})
    pay.status = "DISPUTED"
    booking = db.get(Booking, pay.booking_id)
    recompute(db, booking, "PAYMENT", d.get("id"))
    messaging.queue(db, resort_id=resort.id, booking_id=booking.id, event_code="PAYMENT_DISPUTE", channel="EMAIL",
                    to="accounts@resort.invalid", subject=f"Dispute on {booking.booking_reference}",
                    body=f"The bank raised a dispute for payment {pay.provider_payment_id} ({fmt_inr(pay.amount)}).",
                    dedupe_key=f"dispute:{d.get('id')}:EMAIL")
    write_audit(db, resort_id=resort.id, actor_user_id=None, entity_name="payments", entity_id=pay.id,
                action="DISPUTE_OPENED", before=None, after={"dispute": d.get("id")})
    return "dispute recorded; staff notified"


# ---------------------------------------------------------------- offline balance (D-26)

def record_offline(db: Session, resort: Resort, booking: Booking, amount: Decimal, method: str, reference: str | None,
                   actor: int, *, proof_id: int | None = None, confirm_now: bool = False,
                   kind: str | None = None) -> Payment:
    """confirm_now (20 Dec 2026, staff entering money received for a held booking, e.g. a booking site or agent that
    gives no payment link): the booking is confirmed at once and the payment counts as paid on the booking; a second
    person still checks it on Offline payments, and it counts in Accounts after that check (verified_at)."""
    cfg = effective_config(db, resort.id)
    allowed = {"UPI": {"UPI"}, "CASH": {"CASH"}, "UPI_CASH": {"UPI", "CASH"}}.get(cfg.offline_balance_methods or "", set())
    if not allowed:
        raise HTTPException(409, "Offline balance payments are not accepted (administrator setting)")
    if method not in allowed:
        raise HTTPException(422, f"{method} is not accepted at the resort; allowed: {', '.join(sorted(allowed))}")
    # D-39 walk-in paid at the desk; 12 Dec 2026: also any held booking paid straight to the resort's UPI ID (the QR
    # code sent on WhatsApp or shown on the booking page). The booking is confirmed when a person verifies it.
    held = booking.status == "PENDING_PAYMENT"
    # 10 Dec 2026: also while the guest is staying (food bill and balance collected at the front desk).
    if booking.status not in ("CONFIRMED", "CHECKED_IN") and not held:
        raise HTTPException(409, "Offline payments are only for a held booking (advance or full amount), or the "
                                 "balance of a confirmed or checked-in booking")
    if held:
        alloc = db.get(InventoryAllocation, booking.inventory_allocation_id)
        if not alloc or alloc.status != "HELD" or alloc.hold_expires_at <= now():
            raise HTTPException(409, "The hold on these dates has expired: make a new booking")
        if db.scalar(select(Payment).where(Payment.booking_id == booking.id, Payment.status == "PENDING",
                                           Payment.is_offline.is_(True))):
            raise HTTPException(409, "A payment for this booking is already waiting for verification")
        if confirm_now and kind in ("ADVANCE", "FULL"):
            # the amount received is entered by staff: the full amount, or an advance of any amount below the total
            # (it becomes the booking's advance, the non-refundable part)
            if kind == "FULL" and money(amount) != money(booking.total_amount):
                raise HTTPException(422, f"The full amount is {fmt_inr(booking.total_amount)}")
            if kind == "ADVANCE":
                if money(amount) >= money(booking.total_amount):
                    raise HTTPException(422, f"An advance must be less than the total {fmt_inr(booking.total_amount)}; "
                                             f"choose Full for the whole amount")
                if money(amount) != money(booking.non_refundable_amount or 0):
                    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings",
                                entity_id=booking.booking_reference, action="ADVANCE_CHANGED",
                                before={"advance": str(booking.non_refundable_amount)}, after={"advance": str(money(amount))})
                    booking.non_refundable_amount = money(amount)
        allowed_amounts = {money(booking.non_refundable_amount or 0), money(booking.total_amount)}
        if money(amount) not in allowed_amounts:
            raise HTTPException(422, f"A held booking pays the advance ({fmt_inr(booking.non_refundable_amount)}) or "
                                     f"the full amount ({fmt_inr(booking.total_amount)})")
    elif amount <= 0 or amount > booking.amount_due:
        raise HTTPException(422, f"Amount must be between ₹0.01 and the amount due ({fmt_inr(booking.amount_due)})")
    if method == "UPI" and reference:
        reference = reference.strip()
        dup = db.scalar(select(Payment).where(Payment.is_offline.is_(True), Payment.method == "UPI",
                                              Payment.offline_reference == reference,
                                              Payment.status.in_(("PENDING", "SUCCESS"))))
        if dup:
            raise HTTPException(409, f"UPI reference {reference} is already recorded (payment {dup.id})")
    if method == "UPI" and not reference and not proof_id:     # a payment screenshot may stand in for it
        raise HTTPException(422, "Enter the UPI transaction reference")
    kind = ("FULL" if money(amount) == money(booking.total_amount) else "ADVANCE") if held else "BALANCE"
    confirm = confirm_now and held
    pay = Payment(booking_id=booking.id, payment_kind=kind, provider="offline", idempotency_key=_key("off"),
                  amount=money(amount), currency="INR", status="SUCCESS" if confirm else "PENDING", is_offline=True,
                  method=method, offline_reference=reference, recorded_by_user_id=actor, created_at=now(),
                  updated_at=now())
    db.add(pay)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="payments", entity_id=pay.id,
                action="OFFLINE_RECORDED", before=None,
                after={"booking": booking.booking_reference, "amount": pay.amount, "method": method,
                       "reference": reference, "screenshot": proof_id, "booking_confirmed": confirm})
    if confirm:
        alloc = db.scalar(select(InventoryAllocation).where(InventoryAllocation.id == booking.inventory_allocation_id)
                          .with_for_update().execution_options(populate_existing=True))
        _confirm(db, resort, booking, alloc, pay, f"{method} {fmt_inr(pay.amount)} received, entered by staff "
                 f"(to be checked by a second person)", actor)
        recompute(db, booking, "STAFF", f"offline:{pay.id}", actor)
        _notify(db, booking, "PAYMENT_RECEIVED",
                f"{resort.name}: we received {fmt_inr(pay.amount)} ({pay.method}) for booking "
                f"{booking.booking_reference}. Receipt RCPT/{pay.id:06d}. Amount still due: {fmt_inr(booking.amount_due)}.",
                f"Receipt for booking {booking.booking_reference}", f"PAYMENT:{pay.id}")
    if proof_id:
        db.execute(text("UPDATE resort_app.payment_proofs SET payment_id = :p WHERE id = :i"), {"p": pay.id, "i": proof_id})
    if method == "UPI":     # 12 Dec 2026: "payment received? Yes / No" to the resort's WhatsApp number
        from app.services import payment_check
        payment_check.notify(db, resort, pay)
    return pay


def verify_offline(db: Session, resort: Resort, pay: Payment, actor: int, approve: bool, note: str | None) -> Payment:
    desk = pay.is_offline and pay.status == "SUCCESS" and pay.verified_at is None   # counted at once, check pending
    if not pay.is_offline or (pay.status != "PENDING" and not desk):
        raise HTTPException(409, "This is not an offline payment waiting for verification")
    if pay.recorded_by_user_id == actor:
        raise HTTPException(409, "A second person must verify an offline payment (four-eyes rule)")   # DB-029
    booking = db.scalar(select(Booking).where(Booking.id == pay.booking_id).with_for_update().execution_options(populate_existing=True))
    pay.verified_by_user_id, pay.updated_at = actor, now()
    if desk:
        # 20 Dec 2026: the booking was confirmed when staff entered the money; this is the second person's check
        if approve:
            pay.verified_at = now()
        else:
            pay.status, pay.failure_reason = "FAILED", (note or "Money not found at the check")[:200]
            recompute(db, booking, "STAFF", f"offline:{pay.id}", actor)
        write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="payments", entity_id=pay.id,
                    action="OFFLINE_VERIFIED" if approve else "OFFLINE_REJECTED",
                    before={"status": "SUCCESS", "checked": False},
                    after={"status": pay.status, "checked": True, "note": note,
                           "booking": booking.booking_reference, "booking_status": booking.status})
        return pay
    if approve and booking.status == "PENDING_PAYMENT":     # D-39 walk-in, or a held booking paid to the UPI ID
        alloc = db.scalar(select(InventoryAllocation).where(InventoryAllocation.id == booking.inventory_allocation_id)
                          .with_for_update().execution_options(populate_existing=True))
        if alloc.status != "HELD" or alloc.hold_expires_at <= now():
            raise HTTPException(409, "The hold on these dates has expired: return the money and make a new booking")
        pay.status, pay.verified_at = "SUCCESS", now()
        _confirm(db, resort, booking, alloc, pay, "Walk-in payment verified at the desk"
                 if booking.booking_channel == "WALK_IN" else f"{pay.method} payment verified by staff", actor)
        recompute(db, booking, "STAFF", f"offline:{pay.id}", actor)
        _notify(db, booking, "PAYMENT_RECEIVED",
                f"{resort.name}: we received {fmt_inr(pay.amount)} ({pay.method}) for booking "
                f"{booking.booking_reference}. Receipt RCPT/{pay.id:06d}. Amount still due: {fmt_inr(booking.amount_due)}.",
                f"Receipt for booking {booking.booking_reference}", f"PAYMENT:{pay.id}")
    elif approve:
        pay.status, pay.verified_at = "SUCCESS", now()
        recompute(db, booking, "STAFF", f"offline:{pay.id}", actor)
        _notify(db, booking, "PAYMENT_RECEIVED",
                f"{resort.name}: we received {fmt_inr(pay.amount)} ({pay.method}) for booking "
                f"{booking.booking_reference}. Receipt RCPT/{pay.id:06d}. Amount still due: {fmt_inr(booking.amount_due)}.",
                f"Receipt for booking {booking.booking_reference}", f"PAYMENT:{pay.id}")
    else:
        pay.status, pay.failure_reason = "FAILED", (note or "Rejected at verification")[:200]
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="payments", entity_id=pay.id,
                action="OFFLINE_VERIFIED" if approve else "OFFLINE_REJECTED", before={"status": "PENDING"},
                after={"status": pay.status, "note": note})
    return pay


# ---------------------------------------------------------------- refunds (D-29: admin approval)

def _refundable_left(db: Session, pay: Payment) -> Decimal:
    done = db.execute(text("SELECT COALESCE(sum(amount), 0) FROM resort_app.refunds WHERE payment_id = :p "
                           "AND status IN ('PENDING', 'PROCESSING', 'SUCCESS')"), {"p": pay.id}).scalar()
    return pay.amount - done


def request_refund(db: Session, resort: Resort, pay: Payment, amount: Decimal, reason: str, actor: int) -> Refund:
    if pay.status not in ("SUCCESS", "PARTIALLY_REFUNDED"):
        raise HTTPException(409, "Only a successful payment can be refunded")
    if amount <= 0 or amount > _refundable_left(db, pay):
        raise HTTPException(422, f"Refund must be between ₹0.01 and {fmt_inr(_refundable_left(db, pay))}")
    r = Refund(payment_id=pay.id, idempotency_key=_key("rfnd"), amount=money(amount), status="PENDING", reason=reason,
               refund_type="MANUAL", initiated_by_user_id=actor, created_at=now(), updated_at=now())
    db.add(r)
    db.flush()
    recompute(db, db.get(Booking, pay.booking_id), "REFUND", f"refund:{r.id}", actor)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="refunds", entity_id=r.id,
                action="REQUESTED", before=None, after={"payment": pay.id, "amount": r.amount, "reason": reason})
    return r


def decide_refund(db: Session, resort: Resort, r: Refund, actor: int, approve: bool, note: str | None) -> Refund:
    if r.status != "PENDING":
        raise HTTPException(409, f"Refund is already {r.status}")
    if r.initiated_by_user_id == actor:
        raise HTTPException(409, "The person who requested a refund cannot approve it")
    r.approved_by_user_id, r.updated_at = actor, now()
    if approve:
        execute_refund(db, resort, r, actor)
    else:
        r.status = "REJECTED"
        r.reason = f"{r.reason or ''} | Rejected: {note or ''}"[:2000]
        recompute(db, db.get(Booking, db.get(Payment, r.payment_id).booking_id), "REFUND", f"refund:{r.id}", actor)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="refunds", entity_id=r.id,
                action="APPROVED" if approve else "REJECTED", before={"status": "PENDING"}, after={"status": r.status})
    return r


def execute_refund(db: Session, resort: Resort, r: Refund, actor: int | None) -> None:
    pay = db.get(Payment, r.payment_id)
    r.method = pay.method
    if pay.is_offline:
        r.status = "SUCCESS"           # cash / UPI returned at the desk
    else:
        res = gw.gateway().refund(pay.provider_payment_id, r.amount, r.idempotency_key,
                                  {"refund_key": r.idempotency_key})
        r.provider_refund_id = res["id"]
        r.status = "SUCCESS" if res["status"] == "processed" else "PROCESSING"
    r.updated_at = now()
    db.flush()
    if r.status == "SUCCESS":
        _refund_succeeded(db, resort, r, actor)


def refund_update(db: Session, resort: Resort, provider_refund_id: str | None, status: str) -> str:
    r = db.scalar(select(Refund).where(Refund.provider_refund_id == provider_refund_id).with_for_update().execution_options(populate_existing=True))
    if r is None:
        return "unknown refund"
    if r.status in ("SUCCESS", "FAILED"):
        return "duplicate"
    r.status, r.updated_at = status, now()
    if status == "SUCCESS":
        _refund_succeeded(db, resort, r, None)
    return f"refund {status.lower()}"


def _refund_succeeded(db: Session, resort: Resort, r: Refund, actor: int | None) -> None:
    pay = db.get(Payment, r.payment_id)
    left = _refundable_left(db, pay)
    pay.status = "REFUNDED" if left <= 0 and not db.execute(text(
        "SELECT 1 FROM resort_app.refunds WHERE payment_id = :p AND status IN ('PENDING','PROCESSING')"),
        {"p": pay.id}).first() else "PARTIALLY_REFUNDED"
    booking = db.get(Booking, pay.booking_id)
    recompute(db, booking, "REFUND", f"refund:{r.id}", actor)
    from app.services import invoices   # credit note if the stay was already invoiced (A6.6, DB-028)
    invoices.credit_note_for_refund(db, resort, booking, r)
    _notify(db, booking, "REFUND_PROCESSED",
            f"{resort.name}: a refund of {fmt_inr(r.amount)} for booking {booking.booking_reference} has been processed.",
            f"Refund for {booking.booking_reference}", f"REFUND:{r.id}")


# ---------------------------------------------------------------- read models

def payment_view(db: Session, booking: Booking) -> dict:
    pays = db.scalars(select(Payment).where(Payment.booking_id == booking.id).order_by(Payment.id)).all()
    ids = [p.id for p in pays] or [-1]
    refunds = db.scalars(select(Refund).where(Refund.payment_id.in_(ids)).order_by(Refund.id)).all()
    sched = sorted(db.scalars(select(ScheduleRow).where(ScheduleRow.booking_id == booking.id)).all(),
                   key=lambda r: SCHEDULE_ORDER[r.payment_component])
    links = db.scalars(select(PaymentLink).where(PaymentLink.booking_id == booking.id).order_by(PaymentLink.id)).all()
    hist = db.execute(text("SELECT old_state::text, new_state::text, amount_paid, amount_due, source, source_ref, "
                           "changed_at FROM resort_app.booking_payment_state_history WHERE booking_id = :b ORDER BY id"),
                      {"b": booking.id}).all()
    return {
        "state": booking.payment_state, "total": booking.total_amount, "amount_paid": booking.amount_paid,
        "amount_refunded": booking.amount_refunded, "amount_due": booking.amount_due, "next_due_at": booking.next_due_at,
        "payments": [{"id": p.id, "receipt": f"RCPT/{p.id:06d}" if p.status in COUNTED else None, "kind": p.payment_kind,
                      "amount": p.amount, "status": p.status, "method": p.method, "offline": p.is_offline,
                      "reference": p.offline_reference or p.provider_payment_id, "order_id": p.provider_order_id,
                      "recorded_by_user_id": p.recorded_by_user_id, "verified_by_user_id": p.verified_by_user_id,
                      "failure_reason": p.failure_reason, "created_at": p.created_at, "verified_at": p.verified_at}
                     for p in pays],
        "refunds": [{"id": r.id, "payment_id": r.payment_id, "amount": r.amount, "status": r.status,
                     "type": r.refund_type, "reason": r.reason, "provider_refund_id": r.provider_refund_id,
                     "initiated_by_user_id": r.initiated_by_user_id, "approved_by_user_id": r.approved_by_user_id,
                     "created_at": r.created_at} for r in refunds],
        "schedule": [{"component": s.payment_component, "due_at": s.due_at, "amount_due": s.amount_due,
                      "amount_paid": s.amount_paid, "status": s.status} for s in sched],
        "links": [{"id": link.id, "amount": link.amount, "status": link.status, "url": link.short_url,
                   "expires_at": link.expires_at, "whatsapp": link.sent_via_whatsapp, "email": link.sent_via_email}
                  for link in links],
        "history": [{"old": h[0], "new": h[1], "amount_paid": h[2], "amount_due": h[3], "source": h[4], "ref": h[5],
                     "at": h[6]} for h in hist],
    }


def receipt(db: Session, resort: Resort, pay: Payment) -> dict:
    if pay.status not in COUNTED:
        raise HTTPException(404, "No receipt: the payment is not successful")
    booking = db.get(Booking, pay.booking_id)
    cust = db.get(Customer, booking.customer_id)
    return {"receipt_number": f"RCPT/{pay.id:06d}", "issued_at": pay.verified_at,
            "resort": {"name": resort.name, "legal_name": resort.legal_name, "gstin": resort.gstin,
                       "address": resort.billing_address},
            "customer": {"name": cust.full_name, "mobile": cust.mobile_e164},
            "booking": {"reference": booking.booking_reference, "check_in": booking.check_in,
                        "check_out": stay_dates.last_day(booking), "total": booking.total_amount,
                        "package": booking.package_code},
            "payment": {"kind": pay.payment_kind, "amount": pay.amount, "method": pay.method,
                        "reference": pay.offline_reference or pay.provider_payment_id, "offline": pay.is_offline},
            "amount_paid_to_date": booking.amount_paid - booking.amount_refunded, "amount_due": booking.amount_due,
            "note": "This is a payment receipt, not a tax invoice. The tax invoice is issued at check-out."}


def open_links(db: Session, resort: Resort) -> list[dict]:
    rows = db.execute(text(
        "SELECT l.id, l.amount, l.status, l.expires_at, l.short_url, l.sent_via_whatsapp, l.sent_via_email, "
        "l.created_at, b.booking_reference, c.full_name, c.mobile_e164, u.display_name AS created_by "
        "FROM resort_app.payment_links l JOIN resort_app.bookings b ON b.id = l.booking_id "
        "JOIN resort_app.customers c ON c.id = b.customer_id LEFT JOIN resort_app.users u ON u.id = l.created_by_user_id "
        "WHERE b.resort_id = :r AND l.status = 'CREATED' ORDER BY l.expires_at"), {"r": resort.id})
    return [dict(r._mapping) for r in rows]

