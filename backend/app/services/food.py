"""Food and menus (A8, B6.8, B6.12.7, A21 kitchen meal sheet) with the decisions of 28 Nov 2026:

* Item 6: food is priced per person (complimentary and fixed-package prices are also supported, as
  A16-12 requires). Prices are kept as history and never edited in place (B6.12.6a).
* Item 7: the deadline (hours before check-in) is an administrator setting, and so is whether late
  changes can be approved. A late change needs an Administrator (food.override_deadline) and a reason;
  each one is recorded in food_selection_overrides (DB-030).
* D-31: which meals are served on the arrival and departure days is set per meal by the administrator;
  middle days have every active meal. Only meals that apply to a date can be chosen (A16-30, DB-031).
* D-32: nothing is chosen automatically - no choice by the deadline means no food service.
* D-33: one option per meal per date (UNIQUE booking, date, meal); persons cannot exceed the guests.
* Item 5: food is refunded in full on cancellation (see cancellation.py).
* Guests choose meals during their first web booking; later changes are made by staff (A2.1, A8.3).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import Booking, BookingAmendment
from app.models_food import FoodMeal, FoodMenuOption, FoodPricingRule, FoodSelection
from app.models_booking import TaxRule
from app.services import stay as stay_dates
from app.services.audit import write_audit
from app.services.config_service import effective_config

MEAL_ORDER = {"BREAKFAST": 0, "LUNCH": 1, "DINNER": 2}
SAC_FOOD = "996331"


class FoodIn(BaseModel):
    service_date: date
    meal_type: str = Field(pattern="^(BREAKFAST|LUNCH|DINNER)$")
    menu_option_id: int
    persons: int = Field(ge=0, le=100)
    special_instructions: str | None = Field(default=None, max_length=500)


def now() -> datetime:
    return datetime.now(timezone.utc)


def money(x) -> Decimal:
    from app.services.pricing import money as m
    return m(x)


# ---------------------------------------------------------------- menu and availability

def meals(db: Session, resort_id: int) -> list[FoodMeal]:
    return sorted(db.scalars(select(FoodMeal).where(FoodMeal.resort_id == resort_id)),
                  key=lambda m: MEAL_ORDER[m.meal_type])


def meal_served(meal: FoodMeal, d: date, check_in: date, check_out: date) -> bool:
    """D-31: arrival and departure days follow the meal's settings; days in between have every active meal."""
    if not meal.is_active or d < check_in or d > check_out:
        return False
    if d == check_in:
        return bool(meal.available_on_arrival_day)
    if d == check_out:
        return bool(meal.available_on_departure_day)
    return True


def _current_prices(db: Session, as_of: datetime) -> list[FoodPricingRule]:
    return list(db.scalars(select(FoodPricingRule).where(
        FoodPricingRule.recorded_at <= as_of,
        or_(FoodPricingRule.superseded_at.is_(None), FoodPricingRule.superseded_at > as_of))))


def price_for(prices: list[FoodPricingRule], option_id: int, d: date) -> FoodPricingRule | None:
    found = [p for p in prices if p.menu_option_id == option_id and p.valid_from <= d and (p.valid_to is None or d <= p.valid_to)]
    return max(found, key=lambda p: (p.valid_from, p.id)) if found else None


def menu_for_stay(db: Session, resort: Resort, check_in: date, check_out: date, as_of: datetime | None = None) -> list[dict]:
    """The meals offered on each date of a stay, with options and prices (shown to guests and staff)."""
    as_of = as_of or now()
    prices = _current_prices(db, as_of)
    all_meals = meals(db, resort.id)
    opts = list(db.scalars(select(FoodMenuOption).where(FoodMenuOption.is_active.is_(True))
                           .order_by(FoodMenuOption.option_number)))
    out = []
    d = check_in
    while d <= check_out:
        day = {"date": d, "day_type": "ARRIVAL" if d == check_in else ("DEPARTURE" if d == check_out else "STAY"), "meals": []}
        for m in all_meals:
            if not meal_served(m, d, check_in, check_out):
                continue
            options = []
            for o in (o for o in opts if o.meal_id == m.id):
                p = price_for(prices, o.id, d)
                if p:
                    options.append({"id": o.id, "number": o.option_number, "name": o.option_name,
                                    "description": o.description, "pricing_type": p.pricing_type, "amount": p.amount})
            if options:
                day["meals"].append({"meal_type": m.meal_type, "display_name": m.display_name, "options": options})
        out.append(day)
        d += timedelta(days=1)
    return out


def deadline(db: Session, resort: Resort, check_in: date) -> datetime:
    """Item 7: food choices close the configured number of hours before check-in (A8.4)."""
    cfg = effective_config(db, resort.id)
    arrive = datetime.combine(check_in, cfg.check_in_time, ZoneInfo(resort.timezone))
    return arrive - timedelta(hours=cfg.food_selection_cutoff_hours)


# ---------------------------------------------------------------- pricing

def food_lines(db: Session, resort: Resort, check_in: date, check_out: date, guests: int, selections: list[FoodIn],
               as_of: datetime | None = None) -> tuple[list[dict], list[str]]:
    """Validate the meal choices for a stay and price them as booking price lines (line type FOOD)."""
    as_of = as_of or now()
    prices = _current_prices(db, as_of)
    by_type = {m.meal_type: m for m in meals(db, resort.id)}
    tax_rules = [t for t in db.scalars(select(TaxRule).where(TaxRule.resort_id == resort.id, TaxRule.is_active.is_(True),
                                                             TaxRule.applies_to == "FOOD"))]
    gst = effective_config(db, resort.id, check_in).gst_enabled   # 9 Dec 2026: GST can be switched off
    lines, errors, seen = [], [], set()
    for s in selections:
        if s.persons == 0:
            continue
        key = (s.service_date, s.meal_type)
        if key in seen:     # D-33: one option per meal per date
            errors.append(f"Choose one option for {s.meal_type.lower()} on {s.service_date:%d %b} (meals cannot be split)")
            continue
        seen.add(key)
        meal = by_type.get(s.meal_type)
        if meal is None or not meal_served(meal, s.service_date, check_in, check_out):
            errors.append(f"{s.meal_type.title()} is not served on {s.service_date:%d %b %Y} for this stay")
            continue
        opt = db.get(FoodMenuOption, s.menu_option_id)
        if opt is None or opt.meal_id != meal.id or not opt.is_active:
            errors.append(f"Menu option {s.menu_option_id} is not a {meal.display_name.lower()} option")
            continue
        if s.persons > guests:
            errors.append(f"{s.persons} persons for {meal.display_name.lower()} on {s.service_date:%d %b} is more than "
                          f"the {guests} guests on the booking")
            continue
        p = price_for(prices, opt.id, s.service_date)
        if p is None:
            errors.append(f"No price is set for {opt.option_name} on {s.service_date:%d %b %Y}")
            continue
        if p.pricing_type == "PER_PERSON":
            qty, unit, label = s.persons, p.amount, f"× {s.persons} persons"
        elif p.pricing_type == "FIXED_PACKAGE":
            qty, unit, label = 1, p.amount, f"package for {s.persons}"
        else:
            qty, unit, label = 1, Decimal(0), f"complimentary, {s.persons} persons"
        total = money(unit * qty)
        detail = []
        if total > 0 and gst:   # 9 Dec 2026: no FOOD tax rule = no tax on food
            detail = [{"tax_rule_id": t.id, "tax_name": t.tax_name, "rate": t.tax_rate,
                       "amount": money(total * t.tax_rate / 100), "sac_code": t.sac_code or SAC_FOOD}
                      for t in tax_rules if t.valid_from <= s.service_date and (t.valid_to is None or s.service_date <= t.valid_to)]
        lines.append({"service_date": s.service_date, "line_type": "FOOD",
                      "description": f"{meal.display_name} – {opt.option_name} ({label})"[:200], "room_id": None,
                      "quantity": Decimal(qty), "unit_amount": money(unit), "line_total": total,
                      "source_rule_id": None, "tax_detail": detail,
                      "tax_amount": sum((d["amount"] for d in detail), Decimal(0))})
    return lines, errors


# ---------------------------------------------------------------- selections

def save_selections(db: Session, booking: Booking, selections: list[FoodIn], actor: int | None) -> list[dict]:
    """Insert or update one row per date and meal (D-33). Returns the rows that changed."""
    by_type = {m.meal_type: m for m in meals(db, booking.resort_id)}
    existing = {(r.service_date, r.meal_id): r for r in db.scalars(select(FoodSelection).where(FoodSelection.booking_id == booking.id))}
    wanted = {(s.service_date, by_type[s.meal_type].id): s for s in selections}
    changed = []
    for key, s in wanted.items():
        row = existing.get(key)
        if row is None:
            if s.persons == 0:
                continue
            row = FoodSelection(booking_id=booking.id, service_date=s.service_date, meal_id=key[1],
                                menu_option_id=s.menu_option_id, guest_quantity=s.persons,
                                special_instructions=s.special_instructions, created_at=now(), updated_at=now(),
                                updated_by_user_id=actor)
            db.add(row)
            db.flush()
            changed.append(row)
        elif (row.menu_option_id, row.guest_quantity, row.special_instructions) != \
                (s.menu_option_id, s.persons, s.special_instructions):
            row.menu_option_id, row.guest_quantity, row.special_instructions = s.menu_option_id, s.persons, s.special_instructions
            row.updated_at, row.updated_by_user_id = now(), actor
            changed.append(row)
    for key, row in existing.items():
        if key not in wanted and row.guest_quantity > 0:      # removed: keep the row with 0 persons
            row.guest_quantity, row.updated_at, row.updated_by_user_id = 0, now(), actor
            changed.append(row)
    db.flush()
    return changed


def current_selections(db: Session, booking: Booking) -> list[FoodIn]:
    types = {m.id: m.meal_type for m in meals(db, booking.resort_id)}
    return [FoodIn(service_date=r.service_date, meal_type=types[r.meal_id], menu_option_id=r.menu_option_id,
                   persons=r.guest_quantity, special_instructions=r.special_instructions)
            for r in db.scalars(select(FoodSelection).where(FoodSelection.booking_id == booking.id,
                                                            FoodSelection.guest_quantity > 0))]


def change_meals(db: Session, resort: Resort, booking: Booking, selections: list[FoodIn], reason: str | None,
                 actor: int, permissions: set[str]) -> dict:
    """Staff change the meals of a booking (B8.11 PUT /staff/bookings/{ref}/meals). Re-priced from the current
    food price list; the difference is added to (or taken off) the amount due."""
    from app.services import operations, payments
    booking = operations.lock(db, booking)
    if booking.status not in ("CONFIRMED", "CHECKED_IN"):
        raise HTTPException(409, f"Meals cannot be changed on a {booking.status} booking")
    lines, errors = food_lines(db, resort, booking.check_in, stay_dates.last_day(booking), booking.guest_count, selections)
    if errors:
        raise HTTPException(422, {"message": errors[0], "errors": errors})
    cfg = effective_config(db, resort.id)
    late = now() > deadline(db, resort, booking.check_in)
    before = {(s.service_date, s.meal_type): s for s in current_selections(db, booking)}
    if late:   # item 7, DB-030: a change after the deadline needs an approved override
        if not cfg.food_late_change_allowed:
            raise HTTPException(409, "The food deadline has passed and late changes are not allowed (administrator setting)")
        if "food.override_deadline" not in permissions:
            raise HTTPException(409, f"The food deadline ({deadline(db, resort, booking.check_in).astimezone(ZoneInfo(resort.timezone)):%d %b %Y %I:%M %p}) "
                                     f"has passed. A late change must be approved by an Administrator.")
        if not (reason or "").strip():
            raise HTTPException(422, "Give the reason for approving a change after the food deadline")
    changed = save_selections(db, booking, selections, actor)
    if not changed:
        return {"changed": 0, "amount_due": booking.amount_due, "late": late}
    if late:
        for row in changed:
            db.execute(text("INSERT INTO resort_app.food_selection_overrides (booking_food_selection_id, "
                            "requested_by_user_id, approved_by_user_id, reason) VALUES (:s, NULL, :u, :r)"),
                       {"s": row.id, "u": actor, "r": reason})
    plan_lines, totals = _plan_with_food(db, booking, lines)
    am = BookingAmendment(booking_id=booking.id, amendment_type="FOOD",
                          old_values={"meals": [s.model_dump(mode="json") for s in before.values()], "total": str(booking.total_amount)},
                          new_values={"meals": [s.model_dump(mode="json") for s in selections if s.persons > 0],
                                      "total": str(totals["total"]), "late_override": bool(late), "reason": reason},
                          price_difference=totals["delta"], fee_amount=0, requested_via="VOICE",
                          performed_by_user_id=actor, created_at=now())
    db.add(am)
    db.flush()
    operations._write_lines(db, booking, am, plan_lines, totals)
    operations._charge_for_total_change(db, resort, booking, totals["delta"])
    payments.recompute(db, booking, "AMENDMENT", f"food:{am.id}", actor)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="bookings", entity_id=booking.booking_reference,
                action="MEALS_CHANGED", before={"total": am.old_values["total"]},
                after={"total": booking.total_amount, "difference": totals["delta"], "late_override": late, "reason": reason})
    return {"changed": len(changed), "difference": totals["delta"], "amount_due": booking.amount_due,
            "payment_state": booking.payment_state, "late": late}


def _plan_with_food(db: Session, booking: Booking, food: list[dict]):
    """Current price lines with the FOOD lines replaced by `food`."""
    from app.services import operations
    current, _ = operations._plan_lines(db, booking, None, [])
    keep = [ln for ln in current if ln["line_type"] != "FOOD"]
    cfg = effective_config(db, booking.resort_id)
    from app.services.pricing import round_total
    lines = keep + food
    sub = sum((Decimal(str(ln["line_total"])) for ln in lines), Decimal(0))
    tax = sum((Decimal(str(ln["tax_amount"])) for ln in lines), Decimal(0))
    total = round_total(sub + tax, cfg.rounding_rule)
    return lines, {"subtotal": sub, "tax": tax, "total": total, "delta": total - booking.total_amount}


def clear_for_date_change(db: Session, booking: Booking, actor: int) -> Decimal:
    """Dates changed: meals booked for the old dates no longer apply (staff choose meals for the new dates)."""
    removed = Decimal(0)
    for r in db.scalars(select(FoodSelection).where(FoodSelection.booking_id == booking.id, FoodSelection.guest_quantity > 0)):
        r.guest_quantity, r.updated_at, r.updated_by_user_id = 0, now(), actor
        removed += 1
    db.flush()
    return removed


def booking_meals(db: Session, resort: Resort, booking: Booking) -> dict:
    sel = {(s.service_date, s.meal_type): s for s in current_selections(db, booking)}
    menu = menu_for_stay(db, resort, booking.check_in, stay_dates.last_day(booking))   # corporate: the outing day only
    for day in menu:
        for m in day["meals"]:
            s = sel.get((day["date"], m["meal_type"]))
            m["selection"] = s.model_dump(mode="json") if s else None
    dl = deadline(db, resort, booking.check_in)
    return {"deadline": dl, "open": now() <= dl, "days": menu,
            "no_choice_rule": "No choice by the deadline means no food service (D-32)"}


# ---------------------------------------------------------------- kitchen meal sheet (A21 P1)

def kitchen_sheet(db: Session, resort: Resort, start: date, end: date) -> dict:
    rows = db.execute(text("""
        SELECT s.service_date, m.meal_type::text AS meal_type, m.display_name, o.option_number, o.option_name,
               s.guest_quantity, s.special_instructions, b.booking_reference, b.status::text AS status, c.full_name,
               (CASE WHEN b.whole_resort THEN (SELECT 'Whole ' || lower(rs.property_type) FROM resort_app.resorts rs WHERE rs.id = b.resort_id)
                     ELSE (SELECT string_agg(r.room_name, ', ' ORDER BY r.sort_order) FROM resort_app.allocation_rooms ar
                     JOIN resort_app.rooms r ON r.id = ar.room_id WHERE ar.allocation_id = b.inventory_allocation_id) END) AS rooms
          FROM resort_app.booking_food_selections s
          JOIN resort_app.bookings b ON b.id = s.booking_id
          JOIN resort_app.customers c ON c.id = b.customer_id
          JOIN resort_app.food_meals m ON m.id = s.meal_id
          JOIN resort_app.food_menu_options o ON o.id = s.menu_option_id
         WHERE b.resort_id = :r AND s.guest_quantity > 0 AND b.status IN ('CONFIRMED', 'CHECKED_IN')
           AND s.service_date BETWEEN :s AND :e
         ORDER BY s.service_date, m.meal_type, o.option_number, b.booking_reference"""),
        {"r": resort.id, "s": start, "e": end}).all()
    summary: dict[tuple, dict] = {}
    for r in rows:
        k = (r.service_date, r.meal_type, r.option_name)
        e = summary.setdefault(k, {"date": r.service_date, "meal": r.display_name, "meal_type": r.meal_type,
                                   "option": r.option_name, "persons": 0, "bookings": []})
        e["persons"] += r.guest_quantity
        e["bookings"].append({"reference": r.booking_reference, "guest": r.full_name, "rooms": r.rooms,
                              "persons": r.guest_quantity, "instructions": r.special_instructions})
    return {"start": start, "end": end, "lines": sorted(summary.values(),
                                                        key=lambda e: (e["date"], MEAL_ORDER[e["meal_type"]], e["option"]))}


# ---------------------------------------------------------------- administration

class MealIn(BaseModel):
    display_name: str = Field(min_length=2, max_length=80)
    is_active: bool = True
    available_on_arrival_day: bool
    available_on_departure_day: bool


class OptionIn(BaseModel):
    meal_id: int
    option_number: int = Field(ge=1, le=9)          # A16-11: at most nine options per meal
    option_name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool = True


class PriceIn(BaseModel):
    menu_option_id: int
    pricing_type: str = Field(default="PER_PERSON", pattern="^(PER_PERSON|COMPLIMENTARY|FIXED_PACKAGE)$")
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    valid_from: date


def admin_view(db: Session, resort: Resort) -> dict:
    prices = _current_prices(db, now())
    opts = list(db.scalars(select(FoodMenuOption).order_by(FoodMenuOption.option_number)))
    out = []
    for m in meals(db, resort.id):
        out.append({"id": m.id, "meal_type": m.meal_type, "display_name": m.display_name, "is_active": m.is_active,
                    "available_on_arrival_day": m.available_on_arrival_day,
                    "available_on_departure_day": m.available_on_departure_day,
                    "options": [{"id": o.id, "option_number": o.option_number, "option_name": o.option_name,
                                 "description": o.description, "is_active": o.is_active,
                                 "price": next(({"pricing_type": p.pricing_type, "amount": p.amount, "valid_from": p.valid_from,
                                                 "rule_id": p.id} for p in sorted(prices, key=lambda p: -p.id)
                                                if p.menu_option_id == o.id), None)}
                                for o in opts if o.meal_id == m.id]})
    cfg = effective_config(db, resort.id)
    return {"meals": out, "deadline_hours": cfg.food_selection_cutoff_hours,
            "late_change_allowed": cfg.food_late_change_allowed}


def update_meal(db: Session, resort: Resort, meal_id: int, body: MealIn, actor: int) -> None:
    m = db.get(FoodMeal, meal_id)
    if m is None or m.resort_id != resort.id:
        raise HTTPException(404, "Meal not found")
    before = {k: getattr(m, k) for k in body.model_fields}
    for k, v in body.model_dump().items():
        setattr(m, k, v)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="food_meals", entity_id=m.id, action="UPDATE",
                before=before, after=body.model_dump())


def save_option(db: Session, resort: Resort, body: OptionIn, actor: int, option_id: int | None = None) -> FoodMenuOption:
    from sqlalchemy.exc import IntegrityError
    meal = db.get(FoodMeal, body.meal_id)
    if meal is None or meal.resort_id != resort.id:
        raise HTTPException(404, "Meal not found")
    sp = db.begin_nested()
    try:
        if option_id is None:
            o = FoodMenuOption(**body.model_dump())
            db.add(o)
        else:
            o = db.get(FoodMenuOption, option_id)
            if o is None:
                raise HTTPException(404, "Option not found")
            for k, v in body.model_dump().items():
                setattr(o, k, v)
        db.flush()
        sp.commit()
    except IntegrityError as exc:
        sp.rollback()
        raise HTTPException(409, f"{meal.display_name} already has option number {body.option_number} or an option "
                                 f"called {body.option_name}") from exc
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="food_menu_options", entity_id=o.id,
                action="UPDATE" if option_id else "CREATE", before=None, after=body.model_dump())
    return o


def set_price(db: Session, resort: Resort, body: PriceIn, actor: int) -> FoodPricingRule:
    """A price change supersedes the option's current price (history kept, B6.12.6a)."""
    opt = db.get(FoodMenuOption, body.menu_option_id)
    if opt is None:
        raise HTTPException(404, "Option not found")
    t = now()
    old = None
    for p in _current_prices(db, t):
        if p.menu_option_id == opt.id and (p.valid_to is None or p.valid_to >= body.valid_from):
            p.superseded_at = t
            old = p
    if old is not None and old.valid_from < body.valid_from:
        # keep the old price for the dates before the change (rows are never edited: insert a closed copy)
        db.add(FoodPricingRule(menu_option_id=opt.id, pricing_type=old.pricing_type, amount=old.amount,
                               valid_from=old.valid_from, valid_to=body.valid_from - timedelta(days=1),
                               recorded_at=t, supersedes_id=old.id))
    rule = FoodPricingRule(menu_option_id=opt.id, pricing_type=body.pricing_type,
                           amount=body.amount if body.pricing_type != "COMPLIMENTARY" else Decimal(0),
                           valid_from=body.valid_from, recorded_at=t, supersedes_id=old.id if old else None)
    db.add(rule)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="food_pricing_rules", entity_id=rule.id,
                action="SUPERSEDE" if old else "CREATE",
                before={"amount": old.amount, "type": old.pricing_type} if old else None,
                after={"option": opt.option_name, "amount": rule.amount, "type": rule.pricing_type, "from": body.valid_from})
    return rule
