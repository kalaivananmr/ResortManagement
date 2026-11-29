"""Phase 4 endpoints: cancellation (staff), resort cancellation, date change (Administrator only),
cancellation policies (Administrator), and guest change / cancellation requests (A5.6, A5.7, A7, B8.11)."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_employee, require_permission
from app.db import get_db
from app.models_booking import Booking
from app.services import cancellation, date_change, otp, policies

staff = APIRouter(prefix="/api/staff", tags=["staff: cancellation"], dependencies=[Depends(require_employee)])
admin = APIRouter(prefix="/api/admin", tags=["admin: date change & policies"], dependencies=[Depends(require_admin)])
guest = APIRouter(prefix="/api", tags=["booking (customer)"])


def _booking(db: Session, ref: str) -> Booking:
    b = db.scalar(select(Booking).where(Booking.booking_reference == ref))
    if b is None:
        raise HTTPException(404, "Booking not found")
    return b


def _perm_for(by: str, user: CurrentUser) -> None:
    need = "booking.resort_cancel" if by == "RESORT" else "booking.cancel_on_behalf"
    if need not in user.permissions:
        raise HTTPException(403, f"Permission '{need}' required")


@staff.get("/bookings/{ref}/cancellation-preview")
def cancellation_preview(ref: str, by: str = "CUSTOMER", db: Session = Depends(get_db),
                         user: CurrentUser = Depends(require_employee)):
    """A7.6: before cancelling, the employee sees the tier, the refund and the non-refundable amount."""
    _perm_for(by, user)
    return cancellation.preview(db, get_resort(db), _booking(db, ref), by)


class CancelIn(BaseModel):
    by: str = Field(default="CUSTOMER", pattern="^(CUSTOMER|RESORT)$")
    reason: str = Field(min_length=3, max_length=500)


@staff.post("/bookings/{ref}/cancel")
def cancel(ref: str, body: CancelIn, db: Session = Depends(get_db), user: CurrentUser = Depends(require_employee)):
    _perm_for(body.by, user)
    return cancellation.cancel(db, get_resort(db), _booking(db, ref), body.by, body.reason, user.user_id)


@staff.get("/requests")
def guest_requests(status: str = "OPEN", db: Session = Depends(get_db),
                   _: CurrentUser = Depends(require_permission("booking.view_all"))):
    rows = db.execute(text(
        "SELECT e.id, e.request_type, e.enquiry_status AS status, e.requested_check_in, e.requested_check_out, "
        "e.enquiry_notes AS message, e.created_at, b.booking_reference, c.full_name, c.mobile_e164 "
        "FROM resort_app.enquiries e JOIN resort_app.bookings b ON b.id = e.booking_id "
        "JOIN resort_app.customers c ON c.id = e.customer_id WHERE e.request_type IS NOT NULL "
        "AND (:s = 'ALL' OR e.enquiry_status = :s) ORDER BY e.id DESC"), {"s": status})
    return [dict(r._mapping) for r in rows]


@staff.post("/requests/{rid}/close")
def close_request(rid: int, db: Session = Depends(get_db), user: CurrentUser = Depends(require_permission("enquiry.manage"))):
    n = db.execute(text("UPDATE resort_app.enquiries SET enquiry_status = 'CLOSED', assigned_user_id = :u, "
                        "updated_at = now() WHERE id = :i AND request_type IS NOT NULL"), {"u": user.user_id, "i": rid}).rowcount
    if not n:
        raise HTTPException(404, "Request not found")
    return {"id": rid, "status": "CLOSED"}


# ---------------------------------------------------------------- date change (Administrator only)

class ChangeIn(BaseModel):
    check_in: date
    check_out: date
    override_rates: dict[str, Decimal] = Field(default_factory=dict)   # "<room id>:<YYYY-MM-DD>" -> rate (D-17l)


class ApplyIn(ChangeIn):
    requested_via: str = Field(default="VOICE", pattern="^(VOICE|WHATSAPP|WEB|MOBILE)$")
    policy_accepted: bool = False


@admin.post("/bookings/{ref}/date-change-quote")
def date_change_quote(ref: str, body: ChangeIn, db: Session = Depends(get_db),
                      _: CurrentUser = Depends(require_permission("booking.change_dates"))):
    if body.check_out <= body.check_in:
        raise HTTPException(422, "Check-out date must be after the check-in date")
    return date_change.public_quote(date_change.quote(db, get_resort(db), _booking(db, ref), body.check_in,
                                                      body.check_out, body.override_rates))


@admin.post("/bookings/{ref}/date-change")
def date_change_apply(ref: str, body: ApplyIn, db: Session = Depends(get_db),
                      user: CurrentUser = Depends(require_permission("booking.change_dates"))):
    if body.check_out <= body.check_in:
        raise HTTPException(422, "Check-out date must be after the check-in date")
    return date_change.apply(db, get_resort(db), _booking(db, ref), body.check_in, body.check_out,
                             body.override_rates, body.requested_via, body.policy_accepted, user.user_id)


@admin.get("/cancellation-policies")
def list_policies(db: Session = Depends(get_db)):
    return policies.list_policies(db, get_resort(db))


@admin.post("/cancellation-policies", status_code=201)
def create_policy(body: policies.PolicyIn, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("config.manage"))):
    return policies.create_policy(db, get_resort(db), body, user.user_id)


# ---------------------------------------------------------------- guest requests (A7.6, A5.6)

class RequestIn(BaseModel):
    request_type: str = Field(pattern="^(CANCEL|DATE_CHANGE|OTHER)$")
    message: str = Field(min_length=3, max_length=1000)
    preferred_check_in: date | None = None
    preferred_check_out: date | None = None


@guest.post("/bookings/{ref}/requests", status_code=201)
def guest_request(ref: str, body: RequestIn, db: Session = Depends(get_db),
                  g: otp.GuestSession = Depends(otp.get_guest)):
    """Guests ask; only resort employees cancel or change dates (A2.1, A7.6, D-17j)."""
    b = _booking(db, ref)
    if b.customer_id != g.customer.id:
        raise HTTPException(404, "Booking not found")
    rid = db.execute(text(
        "INSERT INTO resort_app.enquiries (resort_id, customer_id, channel, requested_check_in, requested_check_out, "
        "guest_count, enquiry_notes, booking_id, request_type) VALUES (:r, :c, 'WEB', :ci, :co, :g, :n, :b, :t) RETURNING id"),
        {"r": b.resort_id, "c": b.customer_id, "ci": body.preferred_check_in, "co": body.preferred_check_out,
         "g": b.guest_count, "n": body.message, "b": b.id, "t": body.request_type}).scalar()
    return {"id": rid, "status": "OPEN", "note": "The resort team will contact you. Cancellations and date changes "
                                                 "are made by the resort."}
