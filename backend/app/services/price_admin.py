"""Administrator management of rooms, price list, special dates, extra-guest charges and
taxes (A9, A9.3, A10, B6.12.6, B6.12.6a).

Price-list history: rates, special dates and extra-guest charges are never edited in place.
An edit closes the old row (superseded_at) and inserts a new one (supersedes_id), so the
price list can be reproduced as of any past moment (DB-058). The runtime database role can
only set superseded_at on these tables (DB-060).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import ChildAgeCharge, GuestChargeRule, PricingRule, Room, RoomType, SpecialDate, TaxRule
from app.services.audit import changed_only, write_audit
from app.services.pricing import DAY_NAMES, PriceList, active_rooms, first_shared_night, nights_of


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _row(obj, fields: list[str]) -> dict:
    return {f: getattr(obj, f) for f in fields}


# ---------------------------------------------------------------- rooms and room types (CR-1)

ROOM_FIELDS = ["room_code", "room_name", "max_guests", "standard_guest_count", "sort_order", "is_active",
               "room_type_id", "size_sqft"]
TYPE_FIELDS = ["type_name", "description", "size_sqft", "max_guests", "standard_guest_count", "is_active"]


class RoomIn(BaseModel):
    """max_guests / standard_guest_count / size_sqft left out on a new room are taken from its room type."""
    model_config = ConfigDict(extra="forbid")
    room_code: str = Field(min_length=1, max_length=20)
    room_name: str = Field(min_length=1, max_length=80)
    max_guests: int | None = Field(default=None, gt=0, le=50)
    standard_guest_count: int | None = Field(default=None, gt=0)
    sort_order: int = 0
    is_active: bool = True
    room_type_id: int | None = None
    size_sqft: int | None = Field(default=None, gt=0, le=100000)


class RoomTypeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type_name: str = Field(min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=300)
    size_sqft: int | None = Field(default=None, gt=0, le=100000)
    max_guests: int = Field(gt=0, le=50)                      # persons per room
    standard_guest_count: int | None = Field(default=None, gt=0)
    is_active: bool = True
    room_count: int = Field(default=0, ge=0, le=50)          # rooms to add now (new type only)

    @model_validator(mode="after")
    def _std(self):
        if self.standard_guest_count and self.standard_guest_count > self.max_guests:
            raise ValueError("Standard occupancy cannot be more than the persons per room")
        return self


class AddRoomsIn(BaseModel):
    count: int = Field(ge=1, le=50)


def room_out(r: Room) -> dict:
    return {"id": r.id, **_row(r, ROOM_FIELDS)}


def type_out(db: Session, t: RoomType) -> dict:
    rooms = list(db.scalars(select(Room).where(Room.room_type_id == t.id)))
    return {"id": t.id, **_row(t, TYPE_FIELDS), "room_count": len(rooms),
            "active_room_count": sum(r.is_active for r in rooms)}


def list_types(db: Session, resort: Resort) -> list[dict]:
    return [type_out(db, t) for t in db.scalars(select(RoomType).where(RoomType.resort_id == resort.id)
                                                 .order_by(RoomType.is_active.desc(), RoomType.id))]


def _type(db: Session, resort: Resort, type_id: int) -> RoomType:
    t = db.get(RoomType, type_id)
    if t is None or t.resort_id != resort.id:
        raise HTTPException(422, "Unknown room type")
    return t


def _check_std(max_guests: int, standard: int | None) -> None:
    if standard and standard > max_guests:
        raise HTTPException(422, "Standard occupancy cannot be more than the room's maximum guests")


def save_room(db: Session, resort: Resort, body: RoomIn, actor: int, room_id: int | None = None) -> Room:
    clash = db.scalar(select(Room).where(Room.resort_id == resort.id, Room.room_code == body.room_code,
                                         Room.id != (room_id or -1)))
    if clash:
        raise HTTPException(409, f"Room code {body.room_code} is already used")
    sent = body.model_fields_set
    vals = body.model_dump()
    rtype = _type(db, resort, body.room_type_id) if body.room_type_id is not None else None
    now = _now()
    if room_id is None:
        if rtype is not None:      # a new room starts with its type's size and capacity
            for k in ("max_guests", "standard_guest_count", "size_sqft"):
                if vals[k] is None:
                    vals[k] = getattr(rtype, k)
        if vals["max_guests"] is None:
            raise HTTPException(422, "Give the number of persons the room takes, or choose a room type")
        _check_std(vals["max_guests"], vals["standard_guest_count"])
        r = Room(resort_id=resort.id, created_at=now, updated_at=now, **vals)
        db.add(r)
        db.flush()
        write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="rooms", entity_id=r.id,
                    action="CREATE", before=None, after=room_out(r))
        return r
    r = db.get(Room, room_id)
    if r is None or r.resort_id != resort.id:
        raise HTTPException(404, "Room not found")
    before = room_out(r)
    for k, v in vals.items():
        # Callers that do not send the type or size leave them as they are.
        if k in ("room_type_id", "size_sqft") and k not in sent:
            continue
        if k == "max_guests" and v is None:
            continue
        setattr(r, k, v)
    _check_std(r.max_guests, r.standard_guest_count)
    r.updated_at = now
    db.flush()
    b, a = changed_only(before, room_out(r))
    if a:
        write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="rooms", entity_id=r.id,
                    action="UPDATE", before=b, after=a)
    return r


def _next_codes(db: Session, resort: Resort, type_name: str, n: int) -> list[str]:
    """Codes for new rooms of a type: initials and a number, e.g. Deluxe Cottage -> DC1, DC2; Suite -> SUI1."""
    words = "".join(ch if ch.isalnum() else " " for ch in type_name).split()
    prefix = ("".join(w[0] for w in words) if len(words) > 1 else (words[0][:3] if words else "RM")).upper()[:8]
    used = set(db.scalars(select(Room.room_code).where(Room.resort_id == resort.id)))
    codes, i = [], 1
    while len(codes) < n:
        if f"{prefix}{i}" not in used:
            codes.append(f"{prefix}{i}")
        i += 1
    return codes


def add_rooms_of_type(db: Session, resort: Resort, type_id: int, count: int, actor: int) -> list[Room]:
    """Adds `count` rooms of the type, each with the type's size and persons per room."""
    t = _type(db, resort, type_id)
    last = db.scalar(select(func.max(Room.sort_order)).where(Room.resort_id == resort.id)) or 0
    existing = db.scalar(select(func.count()).select_from(Room).where(Room.room_type_id == t.id)) or 0
    return [save_room(db, resort, RoomIn(room_code=code, room_name=f"{t.type_name} {existing + i}",
                                         room_type_id=t.id, sort_order=last + i), actor)
            for i, code in enumerate(_next_codes(db, resort, t.type_name, count), start=1)]


def save_type(db: Session, resort: Resort, body: RoomTypeIn, actor: int, type_id: int | None = None) -> dict:
    name = body.type_name.strip()
    clash = db.scalar(select(RoomType).where(RoomType.resort_id == resort.id,
                                             func.lower(RoomType.type_name) == name.lower(),
                                             RoomType.id != (type_id or -1)))
    if clash:
        raise HTTPException(409, f"Room type {name} already exists")
    vals = {**body.model_dump(exclude={"room_count"}), "type_name": name}
    now = _now()
    if type_id is None:
        t = RoomType(resort_id=resort.id, created_at=now, updated_at=now, **vals)
        db.add(t)
        db.flush()
        write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="room_types", entity_id=t.id,
                    action="CREATE", before=None, after={**_row(t, TYPE_FIELDS), "rooms_added": body.room_count})
        if body.room_count:
            add_rooms_of_type(db, resort, t.id, body.room_count, actor)
        return type_out(db, t)
    if body.room_count:
        raise HTTPException(422, "Add rooms to an existing type with 'Add rooms'")
    t = db.get(RoomType, type_id)
    if t is None or t.resort_id != resort.id:
        raise HTTPException(404, "Room type not found")
    before = _row(t, TYPE_FIELDS)
    for k, v in vals.items():
        setattr(t, k, v)
    t.updated_at = now
    db.flush()
    b, a = changed_only(before, _row(t, TYPE_FIELDS))
    if a:
        write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="room_types", entity_id=t.id,
                    action="UPDATE", before=b, after=a)
    return type_out(db, t)


# ---------------------------------------------------------------- whole property (CR-1)

class WholePropertyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    property_type: str = Field(min_length=1, max_length=40)        # "Villa", "Resort", "Farm house", ...
    whole_property_capacity: int | None = Field(default=None, gt=0, le=500)


def whole_property_out(db: Session, resort: Resort) -> dict:
    rooms = active_rooms(db, resort.id)
    return {"property_type": resort.property_type, "whole_property_capacity": resort.whole_property_capacity,
            "rooms_capacity": sum(r.max_guests for r in rooms), "room_count": len(rooms)}


def save_whole_property(db: Session, resort: Resort, body: WholePropertyIn, actor: int) -> dict:
    before = {"property_type": resort.property_type, "whole_property_capacity": resort.whole_property_capacity}
    resort.property_type = body.property_type.strip()
    resort.whole_property_capacity = body.whole_property_capacity
    b, a = changed_only(before, {"property_type": resort.property_type,
                                 "whole_property_capacity": resort.whole_property_capacity})
    if a:
        write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="resorts", entity_id=resort.id,
                    action="UPDATE", before=b, after=a)
    return whole_property_out(db, resort)


# ---------------------------------------------------------------- special dates

SPECIAL_FIELDS = ["date_type", "label", "start_date", "end_date"]


class SpecialDateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date_type: Literal["FESTIVAL", "LONG_WEEKEND", "SEASON", "PEAK", "OVERRIDE"]
    label: str = Field(min_length=1, max_length=120)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date < self.start_date:
            raise ValueError("End date must be on or after the start date")
        return self


def special_out(s: SpecialDate) -> dict:
    return {"id": s.id, **_row(s, SPECIAL_FIELDS), "recorded_at": s.recorded_at, "superseded_at": s.superseded_at,
            "supersedes_id": s.supersedes_id}


def current_special(db: Session, resort: Resort, sid: int) -> SpecialDate:
    s = db.get(SpecialDate, sid)
    if s is None or s.resort_id != resort.id or s.superseded_at is not None or not s.is_active:
        raise HTTPException(404, "Special date not found (or it was replaced by a newer version)")
    return s


def save_special(db: Session, resort: Resort, body: SpecialDateIn, actor: int, replace_id: int | None = None):
    now = _now()
    old = current_special(db, resort, replace_id) if replace_id else None
    if old:
        old.superseded_at = now
    s = SpecialDate(resort_id=resort.id, is_active=True, recorded_at=now,
                    supersedes_id=old.id if old else None, **body.model_dump())
    db.add(s)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="special_dates", entity_id=s.id,
                action="SUPERSEDE" if old else "CREATE", before=special_out(old) if old else None,
                after=special_out(s))
    return s


def retire_special(db: Session, resort: Resort, sid: int, actor: int) -> SpecialDate:
    s = current_special(db, resort, sid)
    s.superseded_at = _now()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="special_dates", entity_id=s.id,
                action="RETIRE", before={"superseded_at": None}, after={"superseded_at": s.superseded_at})
    return s


# ---------------------------------------------------------------- pricing rules

RULE_FIELDS = ["rule_name", "rule_type", "priority", "valid_from", "valid_to", "day_of_week", "nightly_rate",
               "special_date_id", "min_nights", "room_id"]


class PricingRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_name: str = Field(min_length=1, max_length=120)
    rule_type: Literal["BASE", "WEEKDAY", "WEEKEND", "SPECIAL_DATE", "SEASON", "DATE_OVERRIDE"]
    priority: int = Field(ge=0, le=1000)
    valid_from: date
    valid_to: date | None = None
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    nightly_rate: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    special_date_id: int | None = None
    min_nights: int | None = Field(default=None, ge=1, le=60)
    room_id: int | None = None   # None = whole-resort package rate

    @model_validator(mode="after")
    def _shape(self):
        if self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("Valid-to date is before valid-from date")
        if self.rule_type in ("SPECIAL_DATE", "SEASON") and not self.special_date_id:
            raise ValueError("Special-date and season rules need a special date")
        if self.rule_type not in ("SPECIAL_DATE", "SEASON") and self.special_date_id:
            raise ValueError("Only special-date and season rules can refer to a special date")
        if self.rule_type == "DATE_OVERRIDE" and not self.valid_to:
            raise ValueError("A date override needs an end date")
        return self


def rule_out(r: PricingRule, rooms: dict[int, str] | None = None) -> dict:
    d = {"id": r.id, **_row(r, RULE_FIELDS), "recorded_at": r.recorded_at, "superseded_at": r.superseded_at,
         "supersedes_id": r.supersedes_id, "is_active": r.is_active}
    if rooms is not None:
        d["applies_to"] = "Whole resort (package)" if r.room_id is None else rooms.get(r.room_id, f"room {r.room_id}")
        d["day_name"] = DAY_NAMES[r.day_of_week] if r.day_of_week is not None else None
    return d


def _check_rule(db: Session, resort: Resort, body: PricingRuleIn, ignore_id: int | None) -> None:
    if body.room_id is not None:
        room = db.get(Room, body.room_id)
        if room is None or room.resort_id != resort.id:
            raise HTTPException(422, "Unknown room")
    pl = PriceList(db, resort.id, _now())
    special = None
    if body.special_date_id:
        special = current_special(db, resort, body.special_date_id)
    candidate = PricingRule(id=0, **body.model_dump())
    for other in pl.rules:
        if other.id == ignore_id or other.room_id != body.room_id or other.priority != body.priority:
            continue
        night = first_shared_night(candidate, special, other, pl.special_for(other))
        if night is not None:
            raise HTTPException(409, {"message": f"Rule '{other.rule_name}' (#{other.id}) has the same priority "
                                                 f"{body.priority} and also applies on {night.isoformat()}. "
                                                 f"Give one of them a different priority.",
                                      "conflicting_rule_id": other.id, "night": night.isoformat()})


def current_rule(db: Session, resort: Resort, rid: int) -> PricingRule:
    r = db.get(PricingRule, rid)
    if r is None or r.resort_id != resort.id or r.superseded_at is not None:
        raise HTTPException(404, "Pricing rule not found (or it was replaced by a newer version)")
    return r


def save_rule(db: Session, resort: Resort, body: PricingRuleIn, actor: int, replace_id: int | None = None):
    old = current_rule(db, resort, replace_id) if replace_id else None
    _check_rule(db, resort, body, ignore_id=old.id if old else None)
    now = _now()
    if old:
        old.superseded_at = now
    r = PricingRule(resort_id=resort.id, is_active=True, created_at=now, recorded_at=now,
                    supersedes_id=old.id if old else None, **body.model_dump())
    db.add(r)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="pricing_rules", entity_id=r.id,
                action="SUPERSEDE" if old else "CREATE", before=rule_out(old) if old else None, after=rule_out(r))
    return r


def retire_rule(db: Session, resort: Resort, rid: int, actor: int) -> PricingRule:
    r = current_rule(db, resort, rid)
    r.superseded_at = _now()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="pricing_rules", entity_id=r.id,
                action="RETIRE", before={"superseded_at": None}, after={"superseded_at": r.superseded_at})
    return r


# ---------------------------------------------------------------- extra-guest charges (item 9)

GUEST_FIELDS = ["rule_name", "guest_type", "included_guest_count", "charge_per_guest", "valid_from", "valid_to"]


class GuestChargeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_name: str = Field(min_length=1, max_length=120)
    guest_type: Literal["ADULT", "CHILD", "ANY"]
    included_guest_count: int = Field(default=0, ge=0)
    charge_per_guest: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    valid_from: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _dates(self):
        if self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("Valid-to date is before valid-from date")
        return self


def guest_out(r: GuestChargeRule) -> dict:
    return {"id": r.id, **_row(r, GUEST_FIELDS), "recorded_at": r.recorded_at, "superseded_at": r.superseded_at,
            "supersedes_id": r.supersedes_id}


def _overlap(a1: date, a2: date | None, b1: date, b2: date | None) -> bool:
    return (a2 is None or b1 <= a2) and (b2 is None or a1 <= b2)


def save_guest_charge(db: Session, resort: Resort, body: GuestChargeIn, actor: int, replace_id: int | None = None):
    old = None
    if replace_id:
        old = db.get(GuestChargeRule, replace_id)
        if old is None or old.resort_id != resort.id or old.superseded_at is not None:
            raise HTTPException(404, "Extra-guest charge not found (or it was replaced)")
    pl = PriceList(db, resort.id, _now())
    for o in pl.guest_rules:
        if o.id != (old.id if old else None) and o.guest_type == body.guest_type and \
                _overlap(o.valid_from, o.valid_to, body.valid_from, body.valid_to):
            raise HTTPException(409, f"Charge '{o.rule_name}' for {o.guest_type} already applies from "
                                     f"{o.valid_from}; end it or edit it instead")
    now = _now()
    if old:
        old.superseded_at = now
    r = GuestChargeRule(resort_id=resort.id, is_active=True, recorded_at=now,
                        supersedes_id=old.id if old else None, **body.model_dump())
    db.add(r)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="guest_charge_rules", entity_id=r.id,
                action="SUPERSEDE" if old else "CREATE", before=guest_out(old) if old else None, after=guest_out(r))
    return r


def retire_guest_charge(db: Session, resort: Resort, rid: int, actor: int):
    r = db.get(GuestChargeRule, rid)
    if r is None or r.resort_id != resort.id or r.superseded_at is not None:
        raise HTTPException(404, "Extra-guest charge not found")
    r.superseded_at = _now()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="guest_charge_rules", entity_id=r.id,
                action="RETIRE", before={"superseded_at": None}, after={"superseded_at": r.superseded_at})
    return r


# ---------------------------------------------------------------- child charges by age (14 Dec 2026)

BAND_FIELDS = ["age_from", "age_to", "charge_per_night", "label"]


class ChildAgeChargeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    age_from: int = Field(ge=0, le=17)
    age_to: int = Field(ge=0, le=17)
    charge_per_night: Decimal = Field(ge=0, max_digits=12, decimal_places=2)   # 0 = free
    label: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def _ages(self):
        if self.age_to < self.age_from:
            raise ValueError("'Age to' is below 'age from'")
        self.label = (self.label or "").strip() or None
        return self


def band_out(b: ChildAgeCharge) -> dict:
    return {"id": b.id, **_row(b, BAND_FIELDS), "free": b.charge_per_night <= 0, "recorded_at": b.recorded_at,
            "superseded_at": b.superseded_at, "supersedes_id": b.supersedes_id}


def child_bands(db: Session, resort: Resort) -> dict:
    from app.services.config_service import effective_config
    cfg = effective_config(db, resort.id)
    return {"child_max_age": cfg.child_max_age, "free_child_max_age": cfg.free_child_max_age,
            "bands": [band_out(b) for b in PriceList(db, resort.id, _now()).child_bands]}


def save_child_band(db: Session, resort: Resort, body: ChildAgeChargeIn, actor: int, replace_id: int | None = None):
    from app.services.config_service import effective_config
    old = None
    if replace_id:
        old = db.get(ChildAgeCharge, replace_id)
        if old is None or old.resort_id != resort.id or old.superseded_at is not None:
            raise HTTPException(404, "Child age charge not found (or it was replaced)")
    cfg = effective_config(db, resort.id)
    if body.age_to > cfg.child_max_age:
        raise HTTPException(422, f"Guests older than {cfg.child_max_age} are charged as adults (Configuration: "
                                 f"child maximum age); end the band at {cfg.child_max_age} or below")
    for o in PriceList(db, resort.id, _now()).child_bands:
        if o.id != (old.id if old else None) and o.age_from <= body.age_to and body.age_from <= o.age_to:
            raise HTTPException(409, f"Ages {o.age_from}–{o.age_to} already have a charge; edit that band instead")
    now = _now()
    if old:
        old.superseded_at = now
    b = ChildAgeCharge(resort_id=resort.id, is_active=True, recorded_at=now, supersedes_id=old.id if old else None,
                       **body.model_dump())
    db.add(b)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="child_age_charges", entity_id=b.id,
                action="SUPERSEDE" if old else "CREATE", before=band_out(old) if old else None, after=band_out(b))
    return b


def retire_child_band(db: Session, resort: Resort, bid: int, actor: int):
    b = db.get(ChildAgeCharge, bid)
    if b is None or b.resort_id != resort.id or b.superseded_at is not None:
        raise HTTPException(404, "Child age charge not found")
    b.superseded_at = _now()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="child_age_charges", entity_id=b.id,
                action="RETIRE", before={"superseded_at": None}, after={"superseded_at": b.superseded_at})
    return b


# ---------------------------------------------------------------- taxes (item 8, A10)

TAX_FIELDS = ["tax_name", "tax_rate", "calculation_mode", "applies_to", "valid_from", "valid_to",
              "taxable_value_min", "taxable_value_max", "sac_code", "is_active"]


class TaxRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tax_name: str = Field(min_length=1, max_length=80)
    tax_rate: Decimal = Field(ge=0, le=100, max_digits=7, decimal_places=4)
    calculation_mode: Literal["EXCLUSIVE", "INCLUSIVE"] = "EXCLUSIVE"
    applies_to: Literal["ACCOMMODATION", "FOOD", "GUEST_CHARGE", "SERVICE", "CORPORATE", "ALL"]   # CORPORATE: CR-8
    valid_from: date
    valid_to: date | None = None
    taxable_value_min: Decimal | None = Field(default=None, ge=0)
    taxable_value_max: Decimal | None = Field(default=None, ge=0)
    sac_code: str | None = Field(default=None, max_length=10)

    @model_validator(mode="after")
    def _check(self):
        if self.calculation_mode != "EXCLUSIVE":
            raise ValueError("Tax is added on top of the price (decision on open item 8): use EXCLUSIVE")
        if self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("Valid-to date is before valid-from date")
        if (self.taxable_value_min is not None and self.taxable_value_max is not None
                and self.taxable_value_max < self.taxable_value_min):
            raise ValueError("Band maximum is below the band minimum")
        return self


def tax_out(t: TaxRule) -> dict:
    return {"id": t.id, **_row(t, TAX_FIELDS)}


def _bands_overlap(a: TaxRule | TaxRuleIn, b: TaxRule) -> bool:
    lo = max(a.taxable_value_min or Decimal(0), b.taxable_value_min or Decimal(0))
    his = [x for x in (a.taxable_value_max, b.taxable_value_max) if x is not None]
    return not his or lo <= min(his)


def add_tax(db: Session, resort: Resort, body: TaxRuleIn, actor: int) -> TaxRule:
    """A rate change is a new rule from a date; the old rule is ended (rates are never edited)."""
    for o in db.scalars(select(TaxRule).where(TaxRule.resort_id == resort.id, TaxRule.is_active.is_(True),
                                              TaxRule.tax_name == body.tax_name)):
        # FOOD and SERVICE are taxed only by their own rules; ALL covers rooms and extra-guest charges.
        separate = {"FOOD", "SERVICE"}
        same_scope = o.applies_to == body.applies_to or (
            "ALL" in (o.applies_to, body.applies_to) and not ({o.applies_to, body.applies_to} & separate))
        if same_scope and _overlap(o.valid_from, o.valid_to, body.valid_from, body.valid_to) and _bands_overlap(body, o):
            raise HTTPException(409, f"{o.tax_name} already applies to the same charges, dates and value band "
                                     f"(rule #{o.id}). End that rule first.")
    t = TaxRule(resort_id=resort.id, is_active=True, **body.model_dump())
    db.add(t)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="tax_rules", entity_id=t.id,
                action="CREATE", before=None, after=tax_out(t))
    return t


def end_tax(db: Session, resort: Resort, tid: int, valid_to: date | None, deactivate: bool, actor: int) -> TaxRule:
    t = db.get(TaxRule, tid)
    if t is None or t.resort_id != resort.id:
        raise HTTPException(404, "Tax rule not found")
    before = tax_out(t)
    if valid_to is not None:
        if valid_to < t.valid_from:
            raise HTTPException(422, "End date is before the rule's start date")
        t.valid_to = valid_to
    if deactivate:
        t.is_active = False
    db.flush()
    b, a = changed_only(before, tax_out(t))
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="tax_rules", entity_id=t.id,
                action="END", before=b, after=a)
    return t


# ---------------------------------------------------------------- price list as of a date (A9.3)

def price_list_view(db: Session, resort: Resort, as_of: datetime, start: date, days: int) -> dict:
    pl = PriceList(db, resort.id, as_of)
    rooms = active_rooms(db, resort.id)
    days = max(1, min(days, 62))
    out = []
    for night in nights_of(start, start + timedelta(days=days)):
        row = {"date": night, "day": DAY_NAMES[night.isoweekday() % 7], "rooms": {}, "whole_resort": None}
        for r in rooms:
            rule = pl.rate_for(r.id, night)
            row["rooms"][r.id] = None if rule is None else {"rate": rule.nightly_rate, "rule": rule.rule_name,
                                                           "rule_id": rule.id, "min_nights": rule.min_nights}
        pkg = pl.rate_for(None, night)
        if pkg:
            row["whole_resort"] = {"rate": pkg.nightly_rate, "rule": pkg.rule_name, "rule_id": pkg.id,
                                   "min_nights": pkg.min_nights}
        adult, child = pl.guest_charge("ADULT", night), pl.guest_charge("CHILD", night)
        row["extra_adult"] = adult.charge_per_guest if adult else None
        row["extra_child"] = child.charge_per_guest if child else None
        out.append(row)
    names = {r.id: r.room_name for r in rooms}
    return {"as_of": as_of, "start": start, "days": days,
            "rooms": [{"id": r.id, "name": r.room_name} for r in rooms], "nights": out,
            "rules": [rule_out(r, names) for r in sorted(pl.rules, key=lambda x: (x.room_id or 0, -x.priority))],
            "special_dates": [special_out(s) for s in sorted(pl.specials.values(), key=lambda s: s.start_date)],
            "guest_charges": [guest_out(g) for g in pl.guest_rules],
            "child_bands": [band_out(b) for b in pl.child_bands]}


def history(db: Session, resort: Resort, kind: str) -> list[dict]:
    model, out = {"pricing_rules": (PricingRule, rule_out), "special_dates": (SpecialDate, special_out),
                  "guest_charge_rules": (GuestChargeRule, guest_out),
                  "child_age_charges": (ChildAgeCharge, band_out)}[kind]
    return [out(x) for x in db.scalars(select(model).where(model.resort_id == resort.id).order_by(model.id))]


def taxes(db: Session, resort: Resort) -> list[dict]:
    return [tax_out(t) for t in db.scalars(select(TaxRule).where(TaxRule.resort_id == resort.id)
                                           .order_by(TaxRule.valid_from, TaxRule.tax_name, TaxRule.id))]

