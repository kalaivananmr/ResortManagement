"""/api/staff/* : resort employees only (A2.1, B8.11). Guests receive HTTP 403."""
from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_employee, require_permission
from app.db import get_db
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models_booking import Booking, InventoryAllocation
from app.models_payments import Invoice, Payment, PaymentLink
from app.routers.booking import StayIn
from app.services import config_service, holds, inventory, invoices, operations, payments, terms_service
from app.services.audit import write_audit
from app.services.otp import normalise_mobile
from app.services.pricing import active_rooms, build_quote

router = APIRouter(prefix="/api/staff", tags=["staff"], dependencies=[Depends(require_employee)])


@router.get("/overview")
def overview(db: Session = Depends(get_db), user: CurrentUser = Depends(require_employee)):
    resort = get_resort(db)
    cfg = config_service.effective_config(db, resort.id)
    hr = terms_service.current_version(db, resort.id, "HOUSE_RULES")
    hr_check = terms_service.render_for(db, resort, hr.content)
    rooms = active_rooms(db, resort.id)
    open_items = []
    no_std = [r.room_name for r in rooms if r.standard_guest_count is None]
    if no_std:
        open_items.append(f"Standard occupancy not set for {', '.join(no_std)} (open item 1)")
    if cfg.balance_deadline_type is None:
        open_items.append("Balance payment deadline not set (open item 3)")
    if cfg.rounding_rule is None:
        open_items.append("Money rounding rule not set (D-28)")
    if cfg.max_date_changes is None:
        open_items.append("Date changes disabled until maximum changes is set")
    if not open_items:
        open_items.append("None: every setting needed so far has a value")
    if cfg.payment_link_validity_minutes is None:
        open_items.append("Payment links disabled until validity is set")
    today = config_service.resort_today(db, resort.id)
    cal = inventory.calendar(db, resort, today, 1, detail=True)["calendar"][0]
    return {
        "resort": {"name": resort.name, "code": resort.code, "timezone": resort.timezone},
        "today": today,
        "configuration": {"id": cfg.id, "effective_from": cfg.effective_from, "effective_to": cfg.effective_to,
                          "max_total_guests": cfg.max_total_guests, "child_max_age": cfg.child_max_age,
                          "check_in_time": cfg.check_in_time, "check_out_time": cfg.check_out_time,
                          "advance_amount": cfg.advance_amount, "advance_type": cfg.advance_type,
                          "rooms_bookable_separately": cfg.rooms_bookable_separately, "hold_duration_minutes": cfg.hold_duration_minutes,
                          "rounding_rule": cfg.rounding_rule,
                          "manual_discount_max_percent": cfg.manual_discount_max_percent},
        "rooms": [{"id": r.id, "name": r.room_name, "max_guests": r.max_guests,
                   "standard_guest_count": r.standard_guest_count,
                   "tonight": cal["rooms"][r.id]["status"]} for r in rooms],
        "house_rules": {"version_label": hr.version_label, "publishable": hr_check["publishable"],
                        "missing": hr_check["missing"]},
        "settings_pending_decision": open_items,
        "signed_in_as": {"name": user.display_name, "roles": sorted(user.roles)},
    }


# ---------------------------------------------------------------- availability and bookings

@router.get("/availability")
def availability(start: date, days: int = Query(14, ge=1, le=62), db: Session = Depends(get_db),
                 _: CurrentUser = Depends(require_permission("booking.view_all"))):
    """Staff view: shows holds, bookings and blocks with references (A5.2, A5.7)."""
    return inventory.calendar(db, get_resort(db), start, days, detail=True)


def parse_discount(raw: str | None) -> tuple[Decimal | None, Decimal | None]:
    """18 Dec 2026: the staff discount box takes "10%" (a percentage) or "1000" (a flat amount in rupees).
    Returns (percent, flat)."""
    from decimal import InvalidOperation
    s = (raw or "").strip().replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    if not s:
        return None, None
    is_pct = s.endswith("%")
    try:
        v = Decimal(s.rstrip("%").strip())
    except InvalidOperation:
        raise HTTPException(422, "Enter the discount as a percentage (for example 10%) or an amount (for example 1000)")
    if not v.is_finite() or v <= 0:
        raise HTTPException(422, "The discount must be more than 0")
    if is_pct:
        # 20 Dec 2026: the upper limit is the administrator's maximum (Resort configuration), checked with the price
        return v.quantize(Decimal("0.01")), None
    return None, v.quantize(Decimal("0.01"))


class StaffStayIn(StayIn):
    """A staff quote may include a manual discount (D-34), up to the administrator's maximum.
    18 Dec 2026: `manual_discount` is the text staff type: "10%" = a percentage, "1000" = a flat amount."""
    manual_discount: str | None = Field(default=None, max_length=20)
    # 20 Dec 2026: the field of the screens before 1.11.0 ("Discount %"), still sent by a page the browser kept
    # from before an update. No fixed 100 limit here: "10%" or a number up to 100 is a percentage, a larger number is
    # a flat amount in rupees; the limit is the administrator's maximum, checked with the price.
    manual_discount_percent: str | Decimal | None = Field(default=None, union_mode="left_to_right")
    manual_discount_reason: str | None = Field(default=None, max_length=300)

    def discount_values(self) -> tuple[Decimal | None, Decimal | None]:
        if self.manual_discount and self.manual_discount.strip():
            return parse_discount(self.manual_discount)
        old = str(self.manual_discount_percent if self.manual_discount_percent is not None else "").strip()
        if not old:
            return None, None
        pct, flat = parse_discount(old)
        if flat is not None and flat <= 100:          # the old box was a percentage box
            return flat, None
        return pct, flat

    def to_request(self):
        req = super().to_request()
        req.manual_discount_percent, req.manual_discount_flat = self.discount_values()
        req.manual_discount_reason = self.manual_discount_reason
        return req


def _manual_allowed(body: "StaffStayIn", user: CurrentUser) -> None:
    if any(body.discount_values()):
        if "discount.manual" not in user.permissions:
            raise HTTPException(403, "Permission 'discount.manual' required for a manual discount")
        if not (body.manual_discount_reason or "").strip():
            raise HTTPException(422, "Give the reason for the manual discount")


@router.post("/quotes")
def staff_quote(body: StaffStayIn, db: Session = Depends(get_db), user: CurrentUser = Depends(require_employee)):
    """Same engine as the guest quote (A16-18), plus a staff manual discount if given."""
    _manual_allowed(body, user)
    resort = get_resort(db)
    q = build_quote(db, resort, body.to_request())
    taken = inventory.conflicts(db, resort.id, [r["id"] for r in q["rooms"]], q["check_in"], q["check_out"])
    q["available"], q["unavailable_room_ids"] = not taken, sorted({t["room_id"] for t in taken})
    q.pop("guest_list", None)
    q["deposit_default"] = config_service.effective_config(db, resort.id).security_deposit_amount   # 18 Dec 2026
    return q


class DepositAtBookingIn(BaseModel):
    """18 Dec 2026: a security deposit taken when the booking is made (cash or UPI)."""
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(pattern="^(CASH|UPI)$")
    reference: str | None = Field(default=None, max_length=120)


class PaymentReceivedIn(BaseModel):
    """20 Dec 2026: how the money received while booking was paid; the amount is the advance or the full amount."""
    method: str = Field(pattern="^(CASH|UPI)$")
    reference: str | None = Field(default=None, max_length=120)


class StaffHoldIn(StaffStayIn):
    full_name: str = Field(min_length=2, max_length=160)
    mobile: str = Field(min_length=8, max_length=20)
    email: str | None = Field(default=None, max_length=254)
    channel: str = Field(default="VOICE", pattern="^(VOICE|WHATSAPP|WALK_IN)$")   # D-39: walk-in is a separate channel
    # 18 Dec 2026: the booking source (administrator's list); it sets the channel and whether a payment link is sent.
    booking_source_id: int | None = None
    # 18 Dec 2026: the advance asked for this booking (default: the resort's advance setting); staff may change it.
    advance_amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    deposit: DepositAtBookingIn | None = None
    # 20 Dec 2026: money received while booking (no payment link: a booking site, an agent, cash at the desk). With
    # payment_option ADVANCE (advance_amount) or FULL; the booking is confirmed at once and checked later.
    payment_received: "PaymentReceivedIn | None" = None
    terms_read_to_guest: bool = False
    # A6.5 / B8.12: phone and WhatsApp bookings are paid by a payment link.
    payment_option: str = Field(default="ADVANCE", pattern="^(ADVANCE|FULL)$")
    enquiry_id: int | None = None      # A11: booking made from an enquiry
    send_whatsapp: bool = True
    send_email: bool = False
    whatsapp_opt_in: bool = False     # A12.3: the guest agreed (on the call / in the chat) to WhatsApp updates


@router.post("/bookings", status_code=201)
def create_booking(body: StaffHoldIn, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(require_permission("booking.create_on_behalf")),
                   idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    """Phone / WhatsApp booking by an employee (A5.5, A11, A16-16, A16-18). Same availability and
    pricing as the website. A WhatsApp sender's number counts as verified (A5.5)."""
    _manual_allowed(body, user)
    resort = get_resort(db)
    mobile = normalise_mobile(body.mobile)
    source = None
    if body.booking_source_id is not None:
        from app.services import booking_sources
        source = booking_sources.get_source(db, resort, body.booking_source_id)
        if not source["is_active"]:
            raise HTTPException(422, f"The booking source {source['source_name']} is no longer in use")
        body.channel = source["channel"]
    sends_link = (body.channel != "WALK_IN" and (source is None or source["sends_payment_link"])
                  and body.payment_received is None)
    verified = body.channel == "WHATSAPP"
    cust = holds.find_or_create_customer(db, resort, mobile, body.full_name.strip(), body.email, verified)
    ctx = holds.HoldContext(channel=body.channel, accepted_by="STAFF_VERBAL", actor_user_id=user.user_id,
                            mobile_verified=verified, idempotency_key=idempotency_key)
    cfg = config_service.effective_config(db, resort.id)
    if sends_link and cfg.payment_link_validity_minutes is None:
        raise HTTPException(409, "Payment links are switched off until the administrator sets the link validity")
    b = holds.create_hold(db, resort, body.to_request(), cust, ctx, body.terms_read_to_guest)
    if source:
        b.booking_source_id = source["id"]
    if body.advance_amount is not None:
        # 18 Dec 2026: staff may ask for a different advance on this booking. It becomes the booking's advance
        # (the non-refundable part, as the resort's default advance is).
        from app.services.pricing import money as _money
        adv = _money(body.advance_amount)
        if adv > b.total_amount:
            raise HTTPException(422, f"The advance cannot be more than the total {terms_service.fmt_inr(b.total_amount)}")
        if adv != b.non_refundable_amount:
            write_audit(db, resort_id=resort.id, actor_user_id=user.user_id, entity_name="bookings",
                        entity_id=b.booking_reference, action="ADVANCE_CHANGED",
                        before={"advance": str(b.non_refundable_amount)}, after={"advance": str(adv)})
            b.non_refundable_amount = adv
        db.flush()
    if body.deposit:
        operations.collect_deposit(db, resort, b, body.deposit.amount, body.deposit.method, body.deposit.reference,
                                   user.user_id, stage="BOOKING")
    if body.whatsapp_opt_in:
        from app.services import messaging
        messaging.record_consent(db, cust.id, True, body.channel, user.user_id)
    if body.payment_received:
        pr = body.payment_received
        amount = b.total_amount if body.payment_option == "FULL" else b.non_refundable_amount
        if body.payment_option == "ADVANCE" and amount == b.total_amount:
            body.payment_option = "FULL"
        payments.record_offline(db, resort, b, amount, pr.method, pr.reference, user.user_id, confirm_now=True,
                                kind=body.payment_option)
    b.customer_mobile_verified = cust.mobile_verified_at is not None
    # D-39: a walk-in guest pays at the desk (cash or UPI, verified by a second person); no payment link.
    if sends_link and not db.scalar(select(PaymentLink).where(PaymentLink.booking_id == b.id)):
        # B8.12: the dates are held for exactly the link's validity.
        expires = datetime.now(timezone.utc) + timedelta(minutes=cfg.payment_link_validity_minutes)
        alloc = db.get(InventoryAllocation, b.inventory_allocation_id)
        alloc.hold_expires_at = expires
        payments.create_link(db, resort, b, purpose="BOOKING", option=body.payment_option,
                             via_whatsapp=body.send_whatsapp, via_email=body.send_email, actor=user.user_id,
                             expires_at=expires)
    if body.enquiry_id:
        from app.services import enquiries
        enquiries.link_booking(db, body.enquiry_id, b.id)
    return _staff_view(db, b)


@router.get("/booking-sources")
def booking_source_list(db: Session = Depends(get_db), _: CurrentUser = Depends(require_employee)):
    """18 Dec 2026: the active booking sources, for the staff booking page."""
    from app.services import booking_sources
    return booking_sources.list_sources(db, get_resort(db), active_only=True)


@router.get("/bookings")
def list_bookings(status: str | None = None, db: Session = Depends(get_db),
                  _: CurrentUser = Depends(require_permission("booking.view_all"))):
    return holds.list_bookings(db, get_resort(db), status)


@router.get("/bookings/{reference}")
def get_booking(reference: str, db: Session = Depends(get_db),
                _: CurrentUser = Depends(require_permission("booking.view_all"))):
    return _staff_view(db, _booking(db, reference))


@router.get("/hold-activity")
def hold_activity(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
                  _: CurrentUser = Depends(require_permission("booking.view_all"))):
    """A5.10: customers with repeated expired holds."""
    return holds.hold_activity(db, get_resort(db), days)


# ---------------------------------------------------------------- date blocks (A5.7, B8.6)

class BlockIn(BaseModel):
    start_date: date
    end_date: date
    room_ids: list[int] = Field(default_factory=list)   # empty = whole resort
    reason: str = Field(min_length=3, max_length=500)


@router.get("/date-blocks")
def list_blocks(include_released: bool = False, db: Session = Depends(get_db),
                _: CurrentUser = Depends(require_permission("date_block.manage"))):
    return inventory.list_blocks(db, get_resort(db), include_released)


@router.post("/date-blocks", status_code=201)
def create_block(body: BlockIn, db: Session = Depends(get_db),
                 user: CurrentUser = Depends(require_permission("date_block.manage"))):
    a = inventory.create_block(db, get_resort(db), room_ids=body.room_ids, start=body.start_date,
                               end=body.end_date, reason=body.reason.strip(), actor_id=user.user_id,
                               can_see_refs="booking.view_all" in user.permissions)
    return {"id": a.id, "status": a.status, "start_date": body.start_date, "end_date": body.end_date}


@router.delete("/date-blocks/{block_id}")
def release_block(block_id: int, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("date_block.manage"))):
    a = inventory.release_block(db, get_resort(db), block_id, user.user_id)
    return {"id": a.id, "status": a.status}


# ---------------------------------------------------------------- payments (Phase 3)

def _booking(db: Session, reference: str) -> Booking:
    b = db.scalar(select(Booking).where(Booking.booking_reference == reference))
    if b is None:
        raise HTTPException(404, "Booking not found")
    return b


def _staff_view(db: Session, b: Booking) -> dict:
    from app.services import date_change
    return {**holds.booking_view(db, b, staff=True), "payment_detail": payments.payment_view(db, b),
            "documents": invoices.for_booking(db, b), "amendments": date_change.history(db, b),
            "date_change_count": b.date_change_count, "cancelled_by": b.cancelled_by,
            "cancellation_reason": b.cancellation_reason,
            "policy": (b.cancellation_policy_snapshot or {}),
            "guest_rows": _guest_rows(db, b), "deposit": _deposit(db, b),
            "checked_in_at": b.checked_in_at, "checked_out_at": b.checked_out_at, "bill_sent_at": b.bill_sent_at,
            "id_copies": operations.id_copies(db, b), "booking_source": _source_name(db, b),
            "deposit_default": config_service.effective_config(db, b.resort_id).security_deposit_amount,
            "id_copies_enabled": bool(config_service.effective_config(db, b.resort_id).id_copy_retention_days)}


def _source_name(db: Session, b: Booking) -> str | None:
    if not b.booking_source_id:
        return None
    return db.execute(text("SELECT source_name FROM resort_app.booking_sources WHERE id = :i"),
                      {"i": b.booking_source_id}).scalar()


def _guest_rows(db: Session, b: Booking) -> list[dict]:
    from app.models_booking import BookingGuest
    return [{"id": g.id, "type": g.guest_type, "age": g.age_years, "name": g.guest_name,
             "id_type": g.id_document_type, "id_number": g.id_document_number, "id_verified_at": g.id_verified_at}
            for g in db.scalars(select(BookingGuest).where(BookingGuest.booking_id == b.id).order_by(BookingGuest.id))]


def _deposit(db: Session, b: Booking) -> dict | None:
    from sqlalchemy import text as sa_text
    r = db.execute(sa_text("SELECT amount, method::text AS method, reference, status, deduction, deduction_reason, "
                           "collected_at, returned_at, collected_stage, refund_method::text AS refund_method, "
                           "refund_reference FROM resort_app.security_deposits WHERE booking_id = :b"),
                   {"b": b.id}).first()
    return dict(r._mapping) if r else None


class LinkIn(BaseModel):
    send_whatsapp: bool = True
    send_email: bool = False


@router.post("/bookings/{reference}/payment-link", status_code=201)
def balance_link(reference: str, body: LinkIn, db: Session = Depends(get_db),
                 user: CurrentUser = Depends(require_permission("payment_link.manage"))):
    """A6.5: the same link method collects a balance."""
    resort = get_resort(db)
    b = _booking(db, reference)
    link = payments.create_link(db, resort, b, purpose="BALANCE", option="BALANCE", via_whatsapp=body.send_whatsapp,
                                via_email=body.send_email, actor=user.user_id)
    return {"id": link.id, "url": link.short_url, "amount": link.amount, "expires_at": link.expires_at}


class UpiQrIn(BaseModel):
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)


@router.get("/bookings/{reference}/upi-qr")
def upi_qr(reference: str, amount: Decimal | None = Query(default=None, gt=0), db: Session = Depends(get_db),
           _: CurrentUser = Depends(require_permission("payment_link.manage"))):
    """4 Dec 2026: QR code for the amount to pay, from the resort's main UPI ID (shown to staff)."""
    from app.services import upi_qr as uq
    return uq.for_booking(db, get_resort(db), _booking(db, reference), amount)


@router.post("/bookings/{reference}/upi-qr/send")
def send_upi_qr(reference: str, body: UpiQrIn, db: Session = Depends(get_db),
                user: CurrentUser = Depends(require_permission("payment_link.manage"))):
    """Send the QR code to the guest on WhatsApp (inside the 24-hour window)."""
    from app.services import upi_qr as uq
    return uq.send(db, get_resort(db), _booking(db, reference), body.amount, user.user_id)


@router.post("/bookings/{reference}/share-whatsapp")
def share_payment_whatsapp(reference: str, db: Session = Depends(get_db),
                           user: CurrentUser = Depends(require_permission("payment_link.manage"))):
    """9 Dec 2026: send the guest the payment link and the UPI QR code on WhatsApp in one message."""
    from app.services import upi_qr as uq
    return uq.share_payment(db, get_resort(db), _booking(db, reference), user.user_id)


@router.get("/payment-links")
def open_links(db: Session = Depends(get_db), _: CurrentUser = Depends(require_permission("payment_link.manage"))):
    """A6.5: staff see all open payment links and their expiry times."""
    return payments.open_links(db, get_resort(db))


@router.post("/payment-links/{link_id}/cancel")
def cancel_link(link_id: int, db: Session = Depends(get_db),
                user: CurrentUser = Depends(require_permission("payment_link.manage"))):
    link = db.get(PaymentLink, link_id)
    if link is None:
        raise HTTPException(404, "Link not found")
    payments.cancel_link(db, get_resort(db), link, user.user_id)
    return {"id": link.id, "status": link.status}


class OfflineIn(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(pattern="^(UPI|CASH)$")
    reference: str | None = Field(default=None, max_length=120)
    # 20 Dec 2026: for a held booking, what the money is (an advance of the amount entered, or the full amount)
    kind: str | None = Field(default=None, pattern="^(ADVANCE|FULL)$")


@router.post("/bookings/{reference}/offline-payments", status_code=201)
def record_offline(reference: str, body: OfflineIn, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(require_permission("payment.record_offline"))):
    """D-26 (decided): a balance paid at the resort by UPI or cash. Counts after verification.
    20 Dec 2026: money entered by staff for a held booking confirms the booking at once (checked later)."""
    b = _booking(db, reference)
    p = payments.record_offline(db, get_resort(db), b, body.amount, body.method, body.reference, user.user_id,
                                confirm_now=True, kind=body.kind)
    return {"id": p.id, "status": p.status, "amount": p.amount, "method": p.method, "booking_status": b.status}


@router.get("/offline-payments")
def pending_offline(db: Session = Depends(get_db),
                    _: CurrentUser = Depends(require_permission("payment.verify_offline"))):
    from sqlalchemy import text as sa_text
    rows = db.execute(sa_text(
        "SELECT p.id, p.amount, p.method::text AS method, p.offline_reference, p.created_at, b.booking_reference, "
        "u.display_name AS recorded_by, p.recorded_by_user_id, b.package_code, p.status::text AS status, "
        "b.status::text AS booking_status, "
        "(SELECT max(f.id) FROM resort_app.payment_proofs f WHERE f.payment_id = p.id) AS proof_id, "
        "(SELECT f.read_amount FROM resort_app.payment_proofs f WHERE f.payment_id = p.id ORDER BY f.id DESC LIMIT 1) "
        "AS proof_amount FROM resort_app.payments p "
        "JOIN resort_app.bookings b ON b.id = p.booking_id LEFT JOIN resort_app.users u ON u.id = p.recorded_by_user_id "
        "WHERE p.is_offline AND (p.status = 'PENDING' OR (p.status = 'SUCCESS' AND p.verified_at IS NULL)) "
        "ORDER BY p.id"))
    return [dict(r._mapping) for r in rows]


@router.get("/payment-proofs/{proof_id}")
def payment_proof(proof_id: int, db: Session = Depends(get_db),
                  _: CurrentUser = Depends(require_permission("payment.verify_offline"))):
    """12 Dec 2026: the payment screenshot a guest sent on WhatsApp."""
    from fastapi import Response
    from sqlalchemy import text as sa_text
    row = db.execute(sa_text("SELECT content, mime_type FROM resort_app.payment_proofs WHERE id = :i"),
                     {"i": proof_id}).first()
    if row is None:
        raise HTTPException(404, "Screenshot not found")
    return Response(bytes(row.content), media_type=row.mime_type, headers={"Cache-Control": "no-store"})


class VerifyIn(BaseModel):
    approve: bool = True
    note: str | None = Field(default=None, max_length=200)


@router.post("/offline-payments/{payment_id}/verify")
def verify_offline(payment_id: int, body: VerifyIn, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(require_permission("payment.verify_offline"))):
    p = db.get(Payment, payment_id)
    if p is None:
        raise HTTPException(404, "Payment not found")
    p = payments.verify_offline(db, get_resort(db), p, user.user_id, body.approve, body.note)
    return {"id": p.id, "status": p.status}


@router.get("/bookings/{reference}/receipts/{payment_id}")
def staff_receipt(reference: str, payment_id: int, db: Session = Depends(get_db),
                  _: CurrentUser = Depends(require_permission("booking.view_all"))):
    b = _booking(db, reference)
    p = db.get(Payment, payment_id)
    if p is None or p.booking_id != b.id:
        raise HTTPException(404, "Receipt not found")
    return payments.receipt(db, get_resort(db), p)


@router.post("/bookings/{reference}/invoice", status_code=201)
def issue_invoice(reference: str, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("invoice.issue"))):
    """D-27 (decided): the tax invoice is issued at check-out. Issued after check-out, it goes to the guest's
    WhatsApp as a PDF, as at check-out (12 Dec 2026)."""
    resort, b = get_resort(db), _booking(db, reference)
    inv = invoices.issue_invoice(db, resort, b, user.user_id)
    if b.status == "CHECKED_OUT":
        invoices.send_bill(db, resort, b, inv)
    return invoices.document_view(inv)


@router.post("/bookings/{reference}/send-bill")
def send_bill(reference: str, db: Session = Depends(get_db),
              user: CurrentUser = Depends(require_permission("invoice.issue"))):
    """12 Dec 2026: send the bill (invoice PDF) to the guest's WhatsApp again."""
    from app.services import messaging
    from app.services.pdfs import latest_invoice
    resort, b = get_resort(db), _booking(db, reference)
    inv = latest_invoice(db, b.id)
    if inv is None:
        raise HTTPException(409, "No invoice has been issued for this booking yet")
    nid = invoices.send_bill(db, resort, b, inv, resend=True)
    if not nid:
        raise HTTPException(409, "This booking has no mobile number")
    status = db.execute(text("SELECT status, last_error FROM resort_app.notifications WHERE id = :i"), {"i": nid}).first()
    write_audit(db, resort_id=resort.id, actor_user_id=user.user_id, entity_name="bookings",
                entity_id=b.booking_reference, action="BILL_SENT_WHATSAPP", before=None,
                after={"invoice": inv.document_number, "notification": nid})
    if status.status == "SKIPPED_NO_CONSENT":
        return {"queued": False, "message": "The guest has not agreed to WhatsApp messages, so the bill was not sent "
                                            "on WhatsApp (it goes by email if the guest has one). Share it from the "
                                            "invoice page instead."}
    messaging.dispatch(db, limit=5, channel="WHATSAPP")
    sent = db.execute(text("SELECT status, last_error FROM resort_app.notifications WHERE id = :i"), {"i": nid}).first()
    if sent.status == "FAILED":
        return {"queued": False, "message": f"WhatsApp did not accept the bill: {sent.last_error}"}
    return {"queued": True, "message": f"Bill {inv.document_number} sent to the guest's WhatsApp."}


@router.post("/invoices/{invoice_id}/print")
def print_invoice(invoice_id: int, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("invoice.issue"))):
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise HTTPException(404, "Document not found")
    return invoices.print_document(db, get_resort(db), inv, user.user_id)


class RefundIn(BaseModel):
    payment_id: int
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    reason: str = Field(min_length=3, max_length=500)


@router.post("/bookings/{reference}/refunds", status_code=201)
def request_refund(reference: str, body: RefundIn, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(require_permission("refund.process"))):
    """D-29 (decided): every refund waits for Administrator approval."""
    b = _booking(db, reference)
    p = db.get(Payment, body.payment_id)
    if p is None or p.booking_id != b.id:
        raise HTTPException(404, "Payment not found on this booking")
    r = payments.request_refund(db, get_resort(db), p, body.amount, body.reason, user.user_id)
    return {"id": r.id, "status": r.status, "amount": r.amount}
