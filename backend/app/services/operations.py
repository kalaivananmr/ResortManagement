"""Front-desk operations (A5.6 other changes, A5.9, B8.9) with the decisions of 28-29 Nov 2026:

* D-20: a copy of each adult's photo ID may be stored; it is encrypted and wiped automatically after
  the retention period the administrator sets. ID type and number are mandatory for every adult.
* D-21: no automatic no-show. Late arrivals are listed for staff, who mark a no-show by hand; the
  rooms are released and nothing is refunded.
* D-22: early check-in / late check-out only if the room is free the night before / after; the
  charge is an administrator setting (empty = not offered).
* D-23: a security deposit can be collected at check-in when the administrator has set an amount, and is
  returned at check-out (with any deduction and its reason). CR-9 (8 Dec 2026): the deposit is optional; the
  front desk decides per booking. 18 Dec 2026: it can also be taken when the booking is made; the amount is
  editable (default: the administrator's amount); it is refunded at or after check-out in cash or by UPI.
* 18 Dec 2026: the name of every guest (children too) is captured at check-in; photo ID stays mandatory for adults.
* Item 3: a balance due before check-in blocks check-in unless a manager records an exception;
  at check-out anything unpaid becomes a pending bill.
* D-27: the tax invoice is issued at check-out.
* B8.9: only the listed status transitions are allowed (DB-032); each one locks the booking row, so
  concurrent actions (e.g. cancellation and check-in) cannot both succeed (DB-014).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Resort
from app.models_booking import (Booking, BookingAmendment, BookingGuest, BookingPriceLine, BookingStatusHistory,
                                Customer, InventoryAllocation, current_lines_filter)
from app.models_payments import PaymentLink, Payment, ScheduleRow
from app.services import gateway as gw
from app.services import inventory, invoices, payments
from app.services.audit import write_audit
from app.services.config_service import effective_config, resort_today
from app.services.pricing import money, round_total, service_tax
from app.services.terms_service import fmt_inr

ALLOWED = {  # B8.9
    ("PENDING_PAYMENT", "CONFIRMED"), ("PENDING_PAYMENT", "EXPIRED"), ("CONFIRMED", "CONFIRMED"),
    ("CONFIRMED", "CANCELLED"), ("CONFIRMED", "CHECKED_IN"), ("CONFIRMED", "NO_SHOW"), ("CHECKED_IN", "CHECKED_OUT"),
}
ID_TYPES = ("AADHAAR", "PASSPORT", "DRIVING_LICENCE", "VOTER_ID", "PAN", "OTHER")


def now() -> datetime:
    return datetime.now(timezone.utc)


def lock(db: Session, booking: Booking) -> Booking:
    return db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update().execution_options(populate_existing=True))


def transition(db: Session, booking: Booking, new: str, actor: int | None, reason: str) -> None:
    if (booking.status, new) not in ALLOWED:
        raise HTTPException(409, f"A {booking.status} booking cannot become {new}")
    db.add(BookingStatusHistory(booking_id=booking.id, old_status=booking.status, new_status=new,
                                changed_by_user_id=actor, change_reason=reason, changed_at=now()))
    booking.status, booking.updated_at = new, now()


def _tz(resort: Resort) -> ZoneInfo:
    return ZoneInfo(resort.timezone)


def _rooms(db: Session, booking: Booking) -> list[int]:
    return list(db.execute(text("SELECT room_id FROM resort_app.allocation_rooms WHERE allocation_id = :a"),
                           {"a": booking.inventory_allocation_id}).scalars())


# ---------------------------------------------------------------- price lines for extras

def _plan_lines(db: Session, booking: Booking, core: list[dict] | None, extra: list[dict]) -> tuple[list[dict], dict]:
    """The new current set of price lines and totals (nothing written). `core` replaces the room and
    extra-guest lines (guest-count change); `extra` lines are added (early/late charges)."""
    current = db.scalars(select(BookingPriceLine).where(current_lines_filter(booking.id))).all()
    keep = [{"service_date": c.service_date, "line_type": c.line_type, "description": c.description,
             "quantity": c.quantity, "unit_amount": c.unit_amount, "tax_amount": c.tax_amount,
             "line_total": c.line_total, "source_rule_id": c.source_rule_id, "room_id": c.room_id,
             "tax_detail": c.tax_detail, "discount_amount": c.discount_amount} for c in current]
    if core is not None:
        fields = ("service_date", "line_type", "description", "quantity", "unit_amount", "tax_amount", "line_total",
                  "source_rule_id", "room_id", "tax_detail")
        core = [{**{f: ln[f] for f in fields}, "discount_amount": ln.get("discount_amount", 0)} for ln in core]
        keep = core + [k for k in keep if k["line_type"] not in
                       ("ROOM_NIGHT", "WHOLE_RESORT_NIGHT", "EXTRA_ADULT", "EXTRA_CHILD")]
    lines = keep + extra
    cfg = effective_config(db, booking.resort_id)
    sub = sum((Decimal(str(ln["line_total"])) for ln in lines), Decimal(0))
    tax = sum((Decimal(str(ln["tax_amount"])) for ln in lines), Decimal(0))
    total = round_total(sub + tax, cfg.rounding_rule)
    disc = sum((Decimal(str(ln.get("discount_amount") or 0)) for ln in lines), Decimal(0))
    return lines, {"subtotal": sub, "tax": tax, "total": total, "delta": total - booking.total_amount,
                   "discount": disc}


def _write_lines(db: Session, booking: Booking, am: BookingAmendment, lines: list[dict], totals: dict) -> None:
    """Price lines are insert-only: write the new set linked to the amendment (old sets are kept)."""
    for ln in lines:
        db.add(BookingPriceLine(booking_id=booking.id, amendment_id=am.id, created_at=now(), **{
            **ln, "tax_detail": [{**d, "rate": str(d["rate"]), "amount": str(d["amount"])} for d in (ln["tax_detail"] or [])]}))
    booking.subtotal_amount, booking.tax_amount, booking.total_amount = totals["subtotal"], totals["tax"], totals["total"]
    if "discount" in totals:
        booking.discount_amount = totals["discount"]
    booking.rounding_adjustment = totals["total"] - totals["subtotal"] - totals["tax"]
    booking.updated_at = now()
    db.flush()


def _amend(db: Session, booking: Booking, kind: str, old: dict, new: dict, diff: Decimal, actor: int) -> BookingAmendment:
    am = BookingAmendment(booking_id=booking.id, amendment_type=kind, old_values=old, new_values=new,
                          price_difference=diff, fee_amount=0, requested_via="VOICE", performed_by_user_id=actor,
                          created_at=now())
    db.add(am)
    db.flush()
    return am


def _charge_for_total_change(db: Session, resort: Resort, booking: Booking, delta: Decimal) -> None:
    from app.services.date_change import _reschedule
    _reschedule(db, resort, effective_config(db, resort.id), booking, delta)


# ---------------------------------------------------------------- early check-in / late check-out (D-22)

def _adjacent_free(db: Session, resort: Resort, booking: Booking, night: date) -> list[str]:
    taken = [c for c in inventory.conflicts(db, resort.id, _rooms(db, booking), night, night + timedelta(days=1))
             if c["allocation_id"] != booking.inventory_allocation_id]
    return sorted({c["booking_reference"] or "date block" for c in taken})


def add_service(db: Session, resort: Resort, booking: Booking, kind: str, actor: int) -> dict:
    booking = lock(db, booking)
    cfg = effective_config(db, resort.id)
    early = kind == "EARLY_CHECKIN"
    charge = cfg.early_checkin_charge if early else cfg.late_checkout_charge
    label = "Early check-in" if early else "Late check-out"
    if charge is None:
        raise HTTPException(409, f"{label} is not offered (the administrator has not set a charge)")
    if booking.status not in (("CONFIRMED",) if early else ("CONFIRMED", "CHECKED_IN")):
        raise HTTPException(409, f"{label} cannot be added to a {booking.status} booking")
    if db.scalar(select(BookingAmendment).where(BookingAmendment.booking_id == booking.id,
                                                BookingAmendment.amendment_type == kind)):
        raise HTTPException(409, f"{label} has already been granted")
    corp = booking.package_code == "CORPORATE"
    # 23 Dec 2026: a corporate day outing is one day; staying later than its end time is on the same day, so the
    # next day is not looked at (it stays free for other bookings)
    if early or not corp:
        night = booking.check_in - timedelta(days=1) if early else booking.check_out
        taken = _adjacent_free(db, resort, booking, night)
        if taken:
            raise HTTPException(409, f"{label} is not available: the room is booked on {night:%d %b %Y} ({', '.join(taken)})")
    day = booking.check_in if early or corp else booking.check_out
    if corp:
        at = (cfg.corporate_check_in_time or cfg.check_in_time) if early else (cfg.corporate_check_out_time or cfg.check_out_time)
    else:
        at = cfg.check_in_time if early else cfg.check_out_time
    tax, detail = service_tax(db, resort.id, cfg, day, Decimal(charge))
    lines, totals = _plan_lines(db, booking, None, [{
        "service_date": day, "line_type": kind, "description": f"{label} ({'before' if early else 'after'} "
        f"{at.strftime('%I:%M %p').lstrip('0')})",
        "quantity": Decimal(1), "unit_amount": money(charge), "tax_amount": tax, "line_total": money(charge),
        "source_rule_id": None, "room_id": None, "tax_detail": detail}])
    am = _amend(db, booking, kind, {"total": str(booking.total_amount)},
                {"charge": str(charge), "tax": str(tax), "total": str(totals["total"])}, totals["delta"], actor)
    _write_lines(db, booking, am, lines, totals)
    delta = totals["delta"]
    _charge_for_total_change(db, resort, booking, delta)
    payments.recompute(db, booking, "AMENDMENT", f"{kind.lower()}:{am.id}", actor)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action=kind, before=None, after={"charge": charge, "tax": tax})
    return {"granted": kind, "charge": charge, "tax": tax, "amount_due": booking.amount_due}


# ---------------------------------------------------------------- check-in (A5.9)

def check_in(db: Session, resort: Resort, booking: Booking, guests: list[dict], deposit: dict | None,
             override_reason: str | None, actor: int, permissions: set[str]) -> dict:
    booking = lock(db, booking)
    if booking.status != "CONFIRMED":
        transition(db, booking, "CHECKED_IN", actor, "")      # raises: not an allowed transition (DB-032)
    cfg = effective_config(db, resort.id)
    tz = _tz(resort)
    local_now = now().astimezone(tz)
    today = local_now.date()
    if today < booking.check_in:
        raise HTTPException(409, f"Check-in is from {booking.check_in:%d %b %Y}")
    if today >= booking.check_out:
        raise HTTPException(409, "The stay has ended; mark the booking as a no-show instead")
    early_ok = db.scalar(select(BookingAmendment).where(BookingAmendment.booking_id == booking.id,
                                                        BookingAmendment.amendment_type == "EARLY_CHECKIN"))
    start = cfg.corporate_check_in_time if booking.package_code == "CORPORATE" else cfg.check_in_time
    if today == booking.check_in and local_now.time() < start and not early_ok:
        raise HTTPException(409, f"Check-in time is {start.strftime('%I:%M %p').lstrip('0')}; "
                                 f"grant early check-in first")
    rows = {g.id: g for g in db.scalars(select(BookingGuest).where(BookingGuest.booking_id == booking.id))}
    given = {int(g["guest_id"]): g for g in guests}
    # 23 Dec 2026: one guest's name and photo ID (type and number) are required; the other guests are optional
    # and are entered only when the front desk wants to (replaces "every adult", DB-066 / A5.9 and 18 Dec 2026)
    def has_id(gid: int) -> bool:
        g, row = given.get(gid) or {}, rows[gid]
        name = (g.get("name") or "").strip() or (row.guest_name or "").strip()
        return bool(name and (g.get("id_type") or row.id_document_type)
                    and ((g.get("id_number") or "").strip() or row.id_document_number))
    if not any(has_id(gid) for gid in rows):
        first = next(iter(sorted(rows)), None)
        raise HTTPException(422, {"message": "Enter the name, photo ID type and ID number of at least one guest",
                                  "guest_ids": [first] if first else []})
    for gid, g in given.items():
        if g.get("id_type") and not (g.get("id_number") or "").strip():
            raise HTTPException(422, "Enter the ID number for the photo ID type chosen")
    for gid, g in given.items():
        row = rows.get(gid)
        if row is None:
            raise HTTPException(422, f"Guest {gid} is not on this booking")
        if g.get("id_type") and g["id_type"] not in ID_TYPES:
            raise HTTPException(422, f"ID type must be one of {', '.join(ID_TYPES)}")
        row.guest_name = (g.get("name") or row.guest_name or "")[:160] or None
        if g.get("id_type"):
            row.id_document_type, row.id_document_number = g["id_type"], g["id_number"][:60]
            row.id_verified_by_user_id, row.id_verified_at = actor, now()
    # Item 3: a balance due before check-in must be paid, unless a manager records an exception.
    if booking.amount_due > 0 and booking.next_due_at and booking.next_due_at <= now() \
            and cfg.balance_deadline_type != "AT_CHECK_OUT":
        if not override_reason:
            raise HTTPException(409, {"message": f"Balance {fmt_inr(booking.amount_due)} was due before check-in and is "
                                                 f"unpaid. Collect it, or a manager can record an exception.",
                                      "amount_due": str(booking.amount_due)})
        if "checkin.override" not in permissions:
            raise HTTPException(403, "Only a manager (Administrator) can allow check-in with the balance unpaid")
        write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings",
                    entity_id=booking.booking_reference, action="CHECKIN_BALANCE_EXCEPTION", before=None,
                    after={"amount_due": booking.amount_due, "reason": override_reason})
    dep = None
    if deposit and deposit.get("method"):   # CR-9: optional; 18 Dec 2026: amount editable, default the setting
        amount = deposit.get("amount") or cfg.security_deposit_amount
        if not amount:
            raise HTTPException(422, "Enter the security deposit amount")
        dep = collect_deposit(db, resort, booking, Decimal(amount), deposit["method"], deposit.get("reference"),
                              actor, stage="CHECK_IN", audit=False)
    transition(db, booking, "CHECKED_IN", actor, "Checked in at the front desk")
    booking.checked_in_at = now()
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action="CHECK_IN", before={"status": "CONFIRMED"},
                after={"status": "CHECKED_IN", "adults_with_id": sum(1 for r in rows.values() if r.id_document_number),
                       "deposit_id": dep})
    return {"status": booking.status, "checked_in_at": booking.checked_in_at, "deposit_id": dep}


# ---------------------------------------------------------------- security deposit (D-23, 18 Dec 2026)

DEPOSIT_TAKEN = ("PENDING_PAYMENT", "CONFIRMED", "CHECKED_IN")
DEPOSIT_REFUNDABLE = ("CHECKED_OUT", "CANCELLED", "EXPIRED", "NO_SHOW")


def collect_deposit(db: Session, resort: Resort, booking: Booking, amount: Decimal, method: str,
                    reference: str | None, actor: int, *, stage: str, audit: bool = True) -> int:
    """Take the security deposit, at booking (stage BOOKING) or at check-in (CHECK_IN). One per booking."""
    if booking.status not in DEPOSIT_TAKEN:
        raise HTTPException(409, f"A security deposit cannot be taken on a booking that is {booking.status}")
    if method not in ("CASH", "UPI"):
        raise HTTPException(422, "The security deposit is taken in cash or by UPI")
    reference = (reference or "").strip() or None
    if method == "UPI" and not reference:
        raise HTTPException(422, "Enter the UPI reference of the deposit")
    amount = money(amount)
    if amount <= 0:
        raise HTTPException(422, "The security deposit must be more than ₹0")
    if db.execute(text("SELECT 1 FROM resort_app.security_deposits WHERE booking_id = :b"), {"b": booking.id}).first():
        raise HTTPException(409, "A security deposit has already been taken for this booking")
    dep = db.execute(text(
        "INSERT INTO resort_app.security_deposits (booking_id, amount, method, reference, collected_by_user_id, "
        "collected_stage) VALUES (:b, :a, CAST(:m AS resort_app.payment_method), :r, :u, :s) RETURNING id"),
        {"b": booking.id, "a": amount, "m": method, "r": reference, "u": actor, "s": stage}).scalar()
    if audit:
        write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="security_deposits", entity_id=dep,
                    action="COLLECT", before=None,
                    after={"booking": booking.booking_reference, "amount": amount, "method": method,
                           "reference": reference, "stage": stage})
    return dep


def refund_deposit(db: Session, resort: Resort, booking: Booking, deduction: Decimal, deduction_reason: str | None,
                   method: str, reference: str | None, actor: int, *, at_check_out: bool = False) -> Decimal:
    """Refund the deposit, less any deduction, in cash or by UPI (at or after check-out). Returns the amount paid
    back."""
    if not at_check_out and booking.status not in DEPOSIT_REFUNDABLE:
        raise HTTPException(409, "The security deposit is refunded at or after check-out")
    dep = db.execute(text("SELECT id, amount, status FROM resort_app.security_deposits WHERE booking_id = :b "
                          "FOR UPDATE"), {"b": booking.id}).first()
    if dep is None:
        raise HTTPException(404, "No security deposit was taken for this booking")
    if dep.status != "HELD":
        raise HTTPException(409, "The security deposit has already been refunded")
    deduction = money(deduction or 0)
    if deduction < 0 or deduction > dep.amount:
        raise HTTPException(422, f"Deduction must be between ₹0 and the deposit {fmt_inr(dep.amount)}")
    if deduction > 0 and not (deduction_reason or "").strip():
        raise HTTPException(422, "Give the reason for the deduction")
    back = dep.amount - deduction
    if back > 0:
        if method not in ("CASH", "UPI"):
            raise HTTPException(422, "Refund the deposit in cash or by UPI")
        reference = (reference or "").strip() or None
        if method == "UPI" and not reference:
            raise HTTPException(422, "Enter the UPI reference of the deposit refund")
    else:
        method, reference = None, None
    db.execute(text("UPDATE resort_app.security_deposits SET status = 'RETURNED', deduction = :d, "
                    "deduction_reason = :r, returned_by_user_id = :u, returned_at = now(), "
                    "refund_method = CAST(:m AS resort_app.payment_method), refund_reference = :ref WHERE id = :i"),
               {"d": deduction, "r": deduction_reason.strip() if deduction > 0 else None, "u": actor, "i": dep.id,
                "m": method, "ref": reference})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="security_deposits", entity_id=dep.id,
                action="REFUND", before={"status": "HELD", "amount": dep.amount},
                after={"booking": booking.booking_reference, "refunded": back, "deduction": deduction,
                       "method": method, "reference": reference})
    return back


# ---------------------------------------------------------------- photo ID copies (D-20)

def _fernet() -> Fernet:
    return Fernet(settings.id_copy_key.encode())


def store_id_copy(db: Session, resort: Resort, booking: Booking, guest_id: int, content: bytes, content_type: str,
                  actor: int) -> dict:
    cfg = effective_config(db, resort.id)
    if not cfg.id_copy_retention_days:
        raise HTTPException(409, "ID copies are not stored until the administrator sets how long to keep them")
    row = db.get(BookingGuest, guest_id)
    if row is None or row.booking_id != booking.id:
        raise HTTPException(404, "Guest not found on this booking")
    if content_type not in ("image/jpeg", "image/png", "application/pdf"):
        raise HTTPException(422, "Upload a JPEG, PNG or PDF")
    if not content or len(content) > 5 * 1024 * 1024:
        raise HTTPException(422, "The file must be between 1 byte and 5 MB")
    until = now() + timedelta(days=cfg.id_copy_retention_days)
    doc = db.execute(text(
        "INSERT INTO resort_app.guest_id_documents (booking_guest_id, content_type, encrypted_content, size_bytes, "
        "uploaded_by_user_id, delete_after) VALUES (:g, :t, :c, :s, :u, :d) RETURNING id"),
        {"g": guest_id, "t": content_type, "c": _fernet().encrypt(content), "s": len(content), "u": actor,
         "d": until}).scalar()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="guest_id_documents", entity_id=doc,
                action="STORE", before=None, after={"booking": booking.booking_reference, "guest_id": guest_id,
                                                    "delete_after": until, "bytes": len(content)})
    return {"id": doc, "delete_after": until}


def read_id_copy(db: Session, resort: Resort, doc_id: int, actor: int) -> tuple[bytes, str]:
    row = db.execute(text("SELECT encrypted_content, content_type, purged_at FROM resort_app.guest_id_documents "
                          "WHERE id = :i"), {"i": doc_id}).first()
    if row is None:
        raise HTTPException(404, "Document not found")
    if row.purged_at is not None:
        raise HTTPException(410, "This ID copy was deleted at the end of its retention period")
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="guest_id_documents", entity_id=doc_id,
                action="VIEW", before=None, after=None)     # every access to an ID copy is logged
    return _fernet().decrypt(bytes(row.encrypted_content)), row.content_type


def purge_id_copies(db: Session) -> int:
    """D-20: wipe ID copies whose retention period has ended (runs with the hourly jobs)."""
    return db.execute(text("UPDATE resort_app.guest_id_documents SET encrypted_content = NULL, purged_at = now() "
                           "WHERE purged_at IS NULL AND delete_after <= now()")).rowcount


def id_copies(db: Session, booking: Booking) -> list[dict]:
    rows = db.execute(text("SELECT d.id, d.booking_guest_id, d.content_type, d.size_bytes, d.uploaded_at, "
                           "d.delete_after, d.purged_at FROM resort_app.guest_id_documents d JOIN resort_app.booking_guests g "
                           "ON g.id = d.booking_guest_id WHERE g.booking_id = :b ORDER BY d.id"), {"b": booking.id})
    return [dict(r._mapping) for r in rows]


# ---------------------------------------------------------------- check-out

def check_out(db: Session, resort: Resort, booking: Booking, deduction: Decimal, deduction_reason: str | None,
              actor: int, refund_method: str | None = None, refund_reference: str | None = None) -> dict:
    """18 Dec 2026: the deposit is refunded now if a refund method (cash or UPI) is given; otherwise it stays
    held and is refunded after check-out (refund_deposit)."""
    booking = lock(db, booking)
    if booking.status != "CHECKED_IN":
        transition(db, booking, "CHECKED_OUT", actor, "")     # raises
    dep = db.execute(text("SELECT id, amount, status FROM resort_app.security_deposits WHERE booking_id = :b"),
                     {"b": booking.id}).first()
    returned = None
    if dep and dep.status == "HELD" and (refund_method or (deduction and deduction >= dep.amount)):
        returned = refund_deposit(db, resort, booking, deduction, deduction_reason, refund_method or "",
                                  refund_reference, actor, at_check_out=True)
    transition(db, booking, "CHECKED_OUT", actor, "Checked out at the front desk")
    booking.checked_out_at = now()
    # Item 3: whatever is still unpaid at check-out is a pending bill.
    for r in db.scalars(select(ScheduleRow).where(ScheduleRow.booking_id == booking.id, ScheduleRow.status != "PAID")):
        r.due_at = min(r.due_at, now())
    db.flush()
    state = payments.recompute(db, booking, "STAFF", "check-out", actor)
    inv, inv_note = None, None
    try:   # D-27: the tax invoice is issued at check-out
        sp = db.begin_nested()
        inv = invoices.issue_invoice(db, resort, booking, actor)
        sp.commit()
    except HTTPException as exc:
        sp.rollback()
        inv_note = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
    bill = invoices.send_bill(db, resort, booking, inv) if inv else None     # 12 Dec 2026: the bill on WhatsApp
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action="CHECK_OUT", before={"status": "CHECKED_IN"},
                after={"status": "CHECKED_OUT", "payment_state": state, "deposit_returned": returned,
                       "invoice": inv.document_number if inv else None})
    return {"status": booking.status, "payment_state": state, "amount_due": booking.amount_due,
            "deposit_returned": returned, "deduction": deduction if dep else None,
            "deposit_held": bool(dep and returned is None and dep.status == "HELD"),
            "invoice": inv.document_number if inv else None, "invoice_id": inv.id if inv else None,
            "invoice_note": inv_note, "bill_queued": bool(bill)}


# ---------------------------------------------------------------- no-show (D-21)

def late_arrivals(db: Session, resort: Resort) -> list[dict]:
    cfg = effective_config(db, resort.id)
    rows = db.execute(text("""
        SELECT b.booking_reference AS reference, b.check_in, (CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in ELSE b.check_out END) AS check_out, c.full_name AS guest, c.mobile_e164 AS mobile,
               b.guest_count, b.payment_state::text AS payment_state, b.amount_paid
          FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id
         WHERE b.resort_id = :r AND b.status = 'CONFIRMED'
           AND (b.check_in + CAST(:t AS time)) AT TIME ZONE :tz + make_interval(hours => :h) <= now()
         ORDER BY b.check_in"""), {"r": resort.id, "t": cfg.check_in_time, "tz": resort.timezone,
                                    "h": cfg.late_arrival_alert_hours})
    return [dict(r._mapping) for r in rows]


def mark_no_show(db: Session, resort: Resort, booking: Booking, reason: str, actor: int) -> dict:
    booking = lock(db, booking)
    cfg = effective_config(db, resort.id)
    arrive = datetime.combine(booking.check_in, cfg.check_in_time, _tz(resort))
    if booking.status == "CONFIRMED" and now() < arrive:
        raise HTTPException(409, "A booking can be marked as a no-show only after its check-in time")
    transition(db, booking, "NO_SHOW", actor, f"No-show: {reason}")
    alloc = db.get(InventoryAllocation, booking.inventory_allocation_id)
    if alloc.status in ("HELD", "CONFIRMED"):
        alloc.status, alloc.updated_at = "RELEASED", now()
    for link in db.scalars(select(PaymentLink).where(PaymentLink.booking_id == booking.id, PaymentLink.status == "CREATED")):
        link.status = "CANCELLED"
        pay = db.get(Payment, link.payment_id)
        if pay and pay.status == "INITIATED":
            pay.status, pay.failure_reason = "FAILED", "Booking marked no-show"
        try:
            gw.gateway().cancel_link(link.provider_link_id)
        except gw.GatewayError:
            pass
    db.flush()
    state = payments.recompute(db, booking, "STAFF", "no-show", actor)
    payments._notify(db, booking, "NO_SHOW",
                     f"{resort.name}: booking {booking.booking_reference} for {booking.check_in:%d %b %Y} was marked as a "
                     f"no-show and the {resort.property_type.lower()} released. As per the cancellation policy, no refund is due.",
                     f"Booking {booking.booking_reference}: no-show", "NO_SHOW")
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action="NO_SHOW", before={"status": "CONFIRMED"}, after={"status": "NO_SHOW", "reason": reason})
    return {"status": booking.status, "payment_state": state, "refund": "0.00"}


# ---------------------------------------------------------------- guest count and contact (A5.6 other changes)

def change_guests(db: Session, resort: Resort, booking: Booking, adults: int, child_ages: list[int], actor: int) -> dict:
    from app.services.date_change import _stay_request
    from app.services.pricing import build_quote
    booking = lock(db, booking)
    if booking.status != "CONFIRMED":
        raise HTTPException(409, "Guests can be changed on a confirmed booking before check-in")
    req = _stay_request(db, booking, booking.check_in, booking.check_out)
    req.adults, req.child_ages = adults, child_ages
    q = build_quote(db, resort, req, as_of=booking.price_list_as_of or booking.created_at, booking_window=False)
    old = {"adults": booking.adult_count, "children": booking.child_count, "total": str(booking.total_amount)}
    lines, totals = _plan_lines(db, booking, q["lines"], [])
    am = _amend(db, booking, "GUESTS", old, {"adults": q["guests"]["adults"], "children": q["guests"]["children"],
                                             "total": str(totals["total"])}, totals["delta"], actor)
    _write_lines(db, booking, am, lines, totals)
    delta = totals["delta"]
    db.execute(text("DELETE FROM resort_app.booking_guests WHERE booking_id = :b"), {"b": booking.id})
    for g in q["guest_list"]:
        db.add(BookingGuest(booking_id=booking.id, guest_type=g["guest_type"], age_years=g["age"]))
    booking.guest_count, booking.adult_count, booking.child_count = (q["guests"]["total"], q["guests"]["adults"],
                                                                     q["guests"]["children"])
    _charge_for_total_change(db, resort, booking, delta)
    payments.recompute(db, booking, "AMENDMENT", f"guests:{am.id}", actor)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action="GUESTS_CHANGED", before=old, after={"adults": booking.adult_count, "children": booking.child_count,
                                                            "total": booking.total_amount, "difference": delta})
    return {"total": booking.total_amount, "difference": delta, "amount_due": booking.amount_due,
            "payment_state": booking.payment_state}


def change_contact(db: Session, resort: Resort, booking: Booking, full_name: str, email: str | None, actor: int) -> dict:
    cust = db.get(Customer, booking.customer_id)
    old = {"full_name": cust.full_name, "email": cust.email}
    cust.full_name, cust.email, cust.updated_at = full_name, email, now()
    _amend(db, booking, "CONTACT", old, {"full_name": full_name, "email": email}, Decimal(0), actor)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="customers", entity_id=cust.id,
                action="UPDATE", before=old, after={"full_name": full_name, "email": email})
    return {"full_name": full_name, "email": email}


# ---------------------------------------------------------------- front-desk day view

def front_desk(db: Session, resort: Resort) -> dict:
    today = resort_today(db, resort.id)

    def q(where: str) -> list[dict]:
        return [dict(r._mapping) for r in db.execute(text(f"""
            SELECT b.booking_reference AS reference, b.status::text AS status, b.check_in, (CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in ELSE b.check_out END) AS check_out, b.package_code,
                   c.full_name AS guest, c.mobile_e164 AS mobile, b.guest_count, b.adult_count, b.amount_due,
                   b.payment_state::text AS payment_state, b.checked_in_at, b.checked_out_at,
                   (CASE WHEN b.whole_resort THEN (SELECT 'Whole ' || lower(rs.property_type) FROM resort_app.resorts rs WHERE rs.id = b.resort_id)
                     ELSE (SELECT string_agg(r.room_name, ', ' ORDER BY r.sort_order) FROM resort_app.allocation_rooms ar
                     JOIN resort_app.rooms r ON r.id = ar.room_id WHERE ar.allocation_id = b.inventory_allocation_id) END) AS rooms,
                   (SELECT status FROM resort_app.security_deposits d WHERE d.booking_id = b.id) AS deposit
              FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id
             WHERE b.resort_id = :r AND {where} ORDER BY b.check_in, b.booking_reference"""), {"r": resort.id, "d": today})]
    return {"today": today,
            # expected guests: arriving today, plus anyone whose stay has started but who has not checked in
            "arrivals": q("((b.check_in = :d AND b.status IN ('CONFIRMED', 'CHECKED_IN')) OR "
                          "(b.status = 'CONFIRMED' AND b.check_in < :d AND b.check_out > :d))"),
            "in_house": q("b.status = 'CHECKED_IN'"),
            # CR-8: a corporate day outing leaves on the same day
            "departures": q("(CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in ELSE b.check_out END) = :d "
                            "AND b.status IN ('CHECKED_IN', 'CHECKED_OUT')"),
            "late_arrivals": late_arrivals(db, resort)}
