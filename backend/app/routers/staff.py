"""/api/staff/* : resort employees only (A2.1, B8.11). Guests receive HTTP 403."""
from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_employee, require_permission
from app.db import get_db
from app.models_booking import Booking
from app.routers.booking import StayIn
from app.services import config_service, holds, inventory, terms_service
from app.services.otp import normalise_mobile
from app.services.pricing import active_rooms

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
                          "advance_amount": cfg.advance_amount, "hold_duration_minutes": cfg.hold_duration_minutes,
                          "rounding_rule": cfg.rounding_rule},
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


class StaffHoldIn(StayIn):
    full_name: str = Field(min_length=2, max_length=160)
    mobile: str = Field(min_length=8, max_length=20)
    email: str | None = Field(default=None, max_length=254)
    channel: str = Field(pattern="^(VOICE|WHATSAPP)$")
    terms_read_to_guest: bool = False


@router.post("/bookings", status_code=201)
def create_booking(body: StaffHoldIn, db: Session = Depends(get_db),
                   user: CurrentUser = Depends(require_permission("booking.create_on_behalf")),
                   idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    """Phone / WhatsApp booking by an employee (A5.5, A11, A16-16, A16-18). Same availability and
    pricing as the website. A WhatsApp sender's number counts as verified (A5.5)."""
    resort = get_resort(db)
    mobile = normalise_mobile(body.mobile)
    verified = body.channel == "WHATSAPP"
    cust = holds.find_or_create_customer(db, resort, mobile, body.full_name.strip(), body.email, verified)
    ctx = holds.HoldContext(channel=body.channel, accepted_by="STAFF_VERBAL", actor_user_id=user.user_id,
                            mobile_verified=verified, idempotency_key=idempotency_key)
    b = holds.create_hold(db, resort, body.to_request(), cust, ctx, body.terms_read_to_guest)
    b.customer_mobile_verified = cust.mobile_verified_at is not None
    return holds.booking_view(db, b, staff=True)


@router.get("/bookings")
def list_bookings(status: str | None = None, db: Session = Depends(get_db),
                  _: CurrentUser = Depends(require_permission("booking.view_all"))):
    return holds.list_bookings(db, get_resort(db), status)


@router.get("/bookings/{reference}")
def get_booking(reference: str, db: Session = Depends(get_db),
                _: CurrentUser = Depends(require_permission("booking.view_all"))):
    b = db.scalar(select(Booking).where(Booking.booking_reference == reference))
    if b is None:
        raise HTTPException(404, "Booking not found")
    return holds.booking_view(db, b, staff=True)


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
