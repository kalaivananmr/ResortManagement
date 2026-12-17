"""/api/admin: rooms, price list, special dates, extra-guest charges and taxes (Administrator only)."""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_permission
from app.db import get_db
from app.models_booking import Room
from app.services import price_admin as pa
from app.services.booking_sources import SourceIn

router = APIRouter(prefix="/api/admin", tags=["admin: rooms & pricing"], dependencies=[Depends(require_admin)])
Manage = Depends(require_permission("config.manage"))


@router.get("/rooms")
def list_rooms(db: Session = Depends(get_db)):
    resort = get_resort(db)
    return [pa.room_out(r) for r in db.scalars(select(Room).where(Room.resort_id == resort.id)
                                               .order_by(Room.sort_order, Room.id))]


@router.post("/rooms", status_code=201)
def add_room(body: pa.RoomIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.room_out(pa.save_room(db, get_resort(db), body, user.user_id))


@router.put("/rooms/{room_id}")
def edit_room(room_id: int, body: pa.RoomIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.room_out(pa.save_room(db, get_resort(db), body, user.user_id, room_id))


# ---------- CR-1: room types and the whole property ----------

@router.get("/room-types")
def list_room_types(db: Session = Depends(get_db)):
    return pa.list_types(db, get_resort(db))


@router.post("/room-types", status_code=201)
def add_room_type(body: pa.RoomTypeIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    """A new room type; `room_count` rooms of the type are added at once with its size and persons per room."""
    return pa.save_type(db, get_resort(db), body, user.user_id)


@router.put("/room-types/{type_id}")
def edit_room_type(type_id: int, body: pa.RoomTypeIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    """Changes the type only; rooms already added keep their own size and capacity."""
    return pa.save_type(db, get_resort(db), body, user.user_id, type_id)


@router.post("/room-types/{type_id}/rooms", status_code=201)
def add_rooms(type_id: int, body: pa.AddRoomsIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return [pa.room_out(r) for r in pa.add_rooms_of_type(db, get_resort(db), type_id, body.count, user.user_id)]


@router.get("/whole-property")
def whole_property(db: Session = Depends(get_db)):
    return pa.whole_property_out(db, get_resort(db))


@router.put("/whole-property")
def save_whole_property(body: pa.WholePropertyIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.save_whole_property(db, get_resort(db), body, user.user_id)


@router.get("/price-list")
def price_list(start: date, days: int = Query(14, ge=1, le=62), as_of: datetime | None = None,
               db: Session = Depends(get_db)):
    """A9.3: the price list as it stood at `as_of` (default: now)."""
    when = as_of or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return pa.price_list_view(db, get_resort(db), when, start, days)


@router.get("/history/{kind}")
def price_history(kind: str, db: Session = Depends(get_db)):
    if kind not in ("pricing_rules", "special_dates", "guest_charge_rules", "child_age_charges"):
        from fastapi import HTTPException
        raise HTTPException(404, "Unknown history")
    return pa.history(db, get_resort(db), kind)


@router.post("/pricing-rules", status_code=201)
def add_rule(body: pa.PricingRuleIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.rule_out(pa.save_rule(db, get_resort(db), body, user.user_id))


@router.put("/pricing-rules/{rule_id}")
def edit_rule(rule_id: int, body: pa.PricingRuleIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    """Edit = close the old row and insert a new one (DB-058)."""
    return pa.rule_out(pa.save_rule(db, get_resort(db), body, user.user_id, rule_id))


@router.delete("/pricing-rules/{rule_id}")
def retire_rule(rule_id: int, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.rule_out(pa.retire_rule(db, get_resort(db), rule_id, user.user_id))


@router.post("/special-dates", status_code=201)
def add_special(body: pa.SpecialDateIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.special_out(pa.save_special(db, get_resort(db), body, user.user_id))


@router.put("/special-dates/{sid}")
def edit_special(sid: int, body: pa.SpecialDateIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.special_out(pa.save_special(db, get_resort(db), body, user.user_id, sid))


@router.delete("/special-dates/{sid}")
def retire_special(sid: int, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.special_out(pa.retire_special(db, get_resort(db), sid, user.user_id))


@router.post("/guest-charges", status_code=201)
def add_guest_charge(body: pa.GuestChargeIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.guest_out(pa.save_guest_charge(db, get_resort(db), body, user.user_id))


@router.put("/guest-charges/{rid}")
def edit_guest_charge(rid: int, body: pa.GuestChargeIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.guest_out(pa.save_guest_charge(db, get_resort(db), body, user.user_id, rid))


@router.delete("/guest-charges/{rid}")
def retire_guest_charge(rid: int, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.guest_out(pa.retire_guest_charge(db, get_resort(db), rid, user.user_id))


class GstIn(BaseModel):
    gst_enabled: bool


@router.get("/gst")
def gst(db: Session = Depends(get_db)):
    from app.services.config_service import effective_config
    cfg = effective_config(db, get_resort(db).id)
    return {"gst_enabled": cfg.gst_enabled, "configuration_id": cfg.id}


@router.put("/gst")
def set_gst(body: GstIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    """14 Dec 2026: add or remove GST on new quotes and bookings."""
    from app.services.config_service import set_gst as _set
    return _set(db, get_resort(db), body.gst_enabled, user.user_id)


# ---------- 14 Dec 2026: what children pay by age (extra bed per night; 0 = free) ----------

@router.get("/child-age-charges")
def child_age_charges(db: Session = Depends(get_db)):
    return pa.child_bands(db, get_resort(db))


@router.post("/child-age-charges", status_code=201)
def add_child_age_charge(body: pa.ChildAgeChargeIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.band_out(pa.save_child_band(db, get_resort(db), body, user.user_id))


@router.put("/child-age-charges/{bid}")
def edit_child_age_charge(bid: int, body: pa.ChildAgeChargeIn, db: Session = Depends(get_db),
                          user: CurrentUser = Manage):
    return pa.band_out(pa.save_child_band(db, get_resort(db), body, user.user_id, bid))


@router.delete("/child-age-charges/{bid}")
def retire_child_age_charge(bid: int, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.band_out(pa.retire_child_band(db, get_resort(db), bid, user.user_id))


@router.get("/tax-rules")
def list_taxes(db: Session = Depends(get_db)):
    return pa.taxes(db, get_resort(db))


@router.post("/tax-rules", status_code=201)
def add_tax(body: pa.TaxRuleIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.tax_out(pa.add_tax(db, get_resort(db), body, user.user_id))


class EndTax(BaseModel):
    valid_to: date | None = None
    deactivate: bool = False


@router.post("/tax-rules/{tid}/end")
def end_tax(tid: int, body: EndTax, db: Session = Depends(get_db), user: CurrentUser = Manage):
    return pa.tax_out(pa.end_tax(db, get_resort(db), tid, body.valid_to, body.deactivate, user.user_id))


# ---------- 18 Dec 2026: booking sources (phone call, WhatsApp, walk-in, ECR Villa, Booking.com, Airbnb, ...) ----------

@router.get("/booking-sources")
def booking_sources_list(db: Session = Depends(get_db)):
    from app.services import booking_sources
    return booking_sources.list_sources(db, get_resort(db))


@router.post("/booking-sources", status_code=201)
def add_booking_source(body: SourceIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    from app.services import booking_sources
    return booking_sources.save_source(db, get_resort(db), body, user.user_id)


@router.put("/booking-sources/{sid}")
def edit_booking_source(sid: int, body: SourceIn, db: Session = Depends(get_db), user: CurrentUser = Manage):
    from app.services import booking_sources
    return booking_sources.save_source(db, get_resort(db), body, user.user_id, sid)
