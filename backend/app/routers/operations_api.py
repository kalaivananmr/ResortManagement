"""Phase 5 endpoints: front desk (check-in/out, ID copies, deposits, early/late, no-show), booking changes
(guests, contact), enquiries and reports (A5.9, A5.6, A11, A21, B8.11)."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_employee, require_permission
from app.db import get_db
from app.models_booking import Booking
from app.services import enquiries, operations, reports

router = APIRouter(prefix="/api/staff", tags=["staff: operations"], dependencies=[Depends(require_employee)])
reports_router = APIRouter(prefix="/api/reports", tags=["reports"], dependencies=[Depends(require_employee)])
Desk = Depends(require_permission("booking.check_in_out"))


def _b(db: Session, ref: str) -> Booking:
    b = db.scalar(select(Booking).where(Booking.booking_reference == ref))
    if b is None:
        raise HTTPException(404, "Booking not found")
    return b


@router.get("/front-desk")
def front_desk(db: Session = Depends(get_db), _: CurrentUser = Desk):
    return operations.front_desk(db, get_resort(db))


class GuestId(BaseModel):
    guest_id: int
    name: str | None = Field(default=None, max_length=160)
    id_type: str | None = None
    id_number: str | None = Field(default=None, max_length=60)


class DepositIn(BaseModel):
    method: str = Field(pattern="^(CASH|UPI)$")
    reference: str | None = Field(default=None, max_length=120)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)   # 18 Dec 2026: editable


class DepositCollectIn(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(pattern="^(CASH|UPI)$")
    reference: str | None = Field(default=None, max_length=120)


class DepositRefundIn(BaseModel):
    deduction: Decimal = Field(default=Decimal(0), ge=0)
    deduction_reason: str | None = Field(default=None, max_length=500)
    method: str = Field(default="", pattern="^(CASH|UPI|)$")
    reference: str | None = Field(default=None, max_length=120)


class CheckInIn(BaseModel):
    guests: list[GuestId] = Field(default_factory=list)
    deposit: DepositIn | None = None
    balance_exception_reason: str | None = Field(default=None, max_length=500)


@router.post("/bookings/{ref}/check-in")
def check_in(ref: str, body: CheckInIn, db: Session = Depends(get_db), user: CurrentUser = Desk):
    return operations.check_in(db, get_resort(db), _b(db, ref), [g.model_dump() for g in body.guests],
                               body.deposit.model_dump() if body.deposit else None, body.balance_exception_reason,
                               user.user_id, user.permissions)


class CheckOutIn(BaseModel):
    deposit_deduction: Decimal = Field(default=Decimal(0), ge=0)
    deduction_reason: str | None = Field(default=None, max_length=500)
    # 18 Dec 2026: refund the deposit now (CASH or UPI), or leave it empty to refund it after check-out.
    deposit_refund_method: str | None = Field(default=None, pattern="^(CASH|UPI)$")
    deposit_refund_reference: str | None = Field(default=None, max_length=120)


@router.post("/bookings/{ref}/check-out")
def check_out(ref: str, body: CheckOutIn, db: Session = Depends(get_db), user: CurrentUser = Desk):
    return operations.check_out(db, get_resort(db), _b(db, ref), body.deposit_deduction, body.deduction_reason,
                                user.user_id, body.deposit_refund_method, body.deposit_refund_reference)


@router.post("/bookings/{ref}/deposit", status_code=201)
def collect_deposit(ref: str, body: DepositCollectIn, db: Session = Depends(get_db), user: CurrentUser = Desk):
    """18 Dec 2026: take the security deposit before check-in (at or after booking)."""
    b = _b(db, ref)
    dep = operations.collect_deposit(db, get_resort(db), b, body.amount, body.method, body.reference, user.user_id,
                                     stage="CHECK_IN" if b.status == "CHECKED_IN" else "BOOKING")
    return {"deposit_id": dep}


@router.post("/bookings/{ref}/deposit/refund")
def refund_deposit(ref: str, body: DepositRefundIn, db: Session = Depends(get_db), user: CurrentUser = Desk):
    """18 Dec 2026: refund the security deposit after check-out, in cash or by UPI, less any deduction."""
    back = operations.refund_deposit(db, get_resort(db), _b(db, ref), body.deduction, body.deduction_reason,
                                     body.method, body.reference, user.user_id)
    return {"refunded": back}


@router.post("/bookings/{ref}/early-check-in")
def early(ref: str, db: Session = Depends(get_db), user: CurrentUser = Desk):
    return operations.add_service(db, get_resort(db), _b(db, ref), "EARLY_CHECKIN", user.user_id)


@router.post("/bookings/{ref}/late-check-out")
def late(ref: str, db: Session = Depends(get_db), user: CurrentUser = Desk):
    return operations.add_service(db, get_resort(db), _b(db, ref), "LATE_CHECKOUT", user.user_id)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/bookings/{ref}/no-show")
def no_show(ref: str, body: ReasonIn, db: Session = Depends(get_db), user: CurrentUser = Desk):
    return operations.mark_no_show(db, get_resort(db), _b(db, ref), body.reason, user.user_id)


@router.get("/late-arrivals")
def late_arrivals(db: Session = Depends(get_db), _: CurrentUser = Desk):
    return operations.late_arrivals(db, get_resort(db))


@router.post("/bookings/{ref}/guests/{guest_id}/id-copy", status_code=201)
async def upload_id(ref: str, guest_id: int, file: UploadFile = File(...), db: Session = Depends(get_db),
                    user: CurrentUser = Desk):
    content = await file.read(5 * 1024 * 1024 + 1)
    return operations.store_id_copy(db, get_resort(db), _b(db, ref), guest_id, content, file.content_type or "",
                                    user.user_id)


@router.get("/bookings/{ref}/id-copies")
def list_ids(ref: str, db: Session = Depends(get_db), _: CurrentUser = Desk):
    return operations.id_copies(db, _b(db, ref))


@router.get("/id-copies/{doc_id}")
def view_id(doc_id: int, db: Session = Depends(get_db),
            user: CurrentUser = Depends(require_permission("id_document.view"))):
    content, ctype = operations.read_id_copy(db, get_resort(db), doc_id, user.user_id)
    return Response(content, media_type=ctype, headers={"Cache-Control": "no-store"})


class GuestsIn(BaseModel):
    adults: int = Field(ge=1, le=100)
    child_ages: list[int] = Field(default_factory=list, max_length=50)


@router.post("/bookings/{ref}/guests")
def change_guests(ref: str, body: GuestsIn, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("booking.amend"))):
    return operations.change_guests(db, get_resort(db), _b(db, ref), body.adults, body.child_ages, user.user_id)


class ContactIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=254)


@router.post("/bookings/{ref}/contact")
def change_contact(ref: str, body: ContactIn, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(require_permission("booking.amend"))):
    return operations.change_contact(db, get_resort(db), _b(db, ref), body.full_name, body.email, user.user_id)


# ---------------------------------------------------------------- enquiries (A11)

@router.get("/enquiries")
def list_enquiries(status: str | None = None, db: Session = Depends(get_db),
                   _: CurrentUser = Depends(require_permission("enquiry.manage"))):
    return enquiries.list_(db, status)


@router.post("/enquiries", status_code=201)
def create_enquiry(body: enquiries.EnquiryIn, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(require_permission("enquiry.manage"))):
    return enquiries.create(db, get_resort(db), body, user.user_id)


@router.patch("/enquiries/{eid}")
def update_enquiry(eid: int, body: enquiries.EnquiryPatch, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(require_permission("enquiry.manage"))):
    return enquiries.update(db, get_resort(db), eid, body, user.user_id)


@router.get("/enquiries/{eid}")
def get_enquiry(eid: int, db: Session = Depends(get_db), _: CurrentUser = Depends(require_permission("enquiry.manage"))):
    return enquiries.get(db, eid)


# ---------------------------------------------------------------- reports (A21)

@reports_router.get("")
def list_reports(user: CurrentUser = Depends(require_employee)):
    return [{"code": c, "title": t, "allowed": p in user.permissions} for c, (t, p) in reports.REPORTS.items()]


@reports_router.get("/{code}")
def report(code: str, start: date, end: date, format: str = "json", db: Session = Depends(get_db),
           user: CurrentUser = Depends(require_employee)):
    if code in reports.REPORTS and reports.REPORTS[code][1] not in user.permissions:
        raise HTTPException(403, f"Permission '{reports.REPORTS[code][1]}' required")
    rep = reports.run(db, get_resort(db), code, start, end)
    if format == "csv":
        return Response(reports.to_csv(rep), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{code}_{start}_{end}.csv"'})
    return rep

