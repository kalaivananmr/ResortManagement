"""Pricing engine (A5.1, A9, A9.2, A9.3, A10, B6.12.6, B6.12.6a).

Business decisions applied (28 Nov 2026, docs/decisions.md):
* CR-6 (4 Dec 2026): rooms are let separately only when the configuration says so
  (rooms_bookable_separately); otherwise every new booking is for the whole property.
* Rooms can be rented separately or together. Each room has its own nightly rate; when every
  room is booked together a whole-resort package rate (pricing rule with room_id NULL) is used
  if one matches that night, otherwise the room rates are added up.
* Standard occupancy is admin-set per room (and optionally for the whole resort). Guests above
  it pay an extra-guest charge per night, with separate adult and child rates.
* Tax is added on top of the price (EXCLUSIVE). Rates and tariff bands are admin-set.
* The total payable is rounded to the nearest ₹10 (rounding_rule NEAREST_10); lines and
  taxes are kept to the paisa and the difference is shown as a rounding adjustment.

Nothing here is hard-coded: every rate, band, limit and rule is read from the database. The
price list is read "as of" a moment in time, so a past booking's price list can be
reproduced (A9.3, needed by the date-change rule D-17k).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Resort, ResortConfiguration
from app.models_booking import ChildAgeCharge, GuestChargeRule, PricingRule, Room, SpecialDate, TaxRule
from app.services.config_service import effective_config
from app.services.occupancy import classify

PAISA = Decimal("0.01")
WEEKEND_NIGHTS = {5, 6}  # Friday and Saturday nights (PostgreSQL day numbers: 0 = Sunday)
DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
RULE_TYPES = ("BASE", "WEEKDAY", "WEEKEND", "SPECIAL_DATE", "SEASON", "DATE_OVERRIDE")
ACCOMMODATION_LINES = ("ROOM_NIGHT", "WHOLE_RESORT_NIGHT")


def money(x: Decimal) -> Decimal:
    return Decimal(x).quantize(PAISA, ROUND_HALF_UP)


def round_total(amount: Decimal, rule: str | None) -> Decimal:
    """D-28 (decided): round to the nearest ₹10, half up. Applied once, to the total payable."""
    if rule == "NEAREST_10":
        return money((amount / 10).quantize(Decimal(1), ROUND_HALF_UP) * 10)
    if rule == "NEAREST_1":
        return money(amount.quantize(Decimal(1), ROUND_HALF_UP))
    if rule == "NONE":
        return money(amount)
    raise HTTPException(409, "The money rounding rule (D-28) is not set; prices cannot be quoted")


def pg_dow(d: date) -> int:
    return d.isoweekday() % 7


def nights_of(check_in: date, check_out: date) -> list[date]:
    """A5.1: billable nights come from calendar dates, not elapsed hours."""
    return [check_in + timedelta(days=i) for i in range((check_out - check_in).days)]


def _current(q, model, as_of: datetime):
    return q.where(model.recorded_at <= as_of,
                   or_(model.superseded_at.is_(None), model.superseded_at > as_of))


class PriceList:
    """The price list (rates, special dates, extra-guest charges) as it stood at `as_of`."""

    def __init__(self, db: Session, resort_id: int, as_of: datetime):
        self.as_of = as_of
        self.rules = list(db.scalars(_current(
            select(PricingRule).where(PricingRule.resort_id == resort_id, PricingRule.is_active.is_(True)),
            PricingRule, as_of)))
        all_specials = list(db.scalars(select(SpecialDate).where(SpecialDate.resort_id == resort_id)))
        self._parent = {s.id: s.supersedes_id for s in all_specials}
        current = [s for s in all_specials if s.is_active and s.recorded_at <= as_of
                   and (s.superseded_at is None or s.superseded_at > as_of)]
        self.specials = {self.root(s.id): s for s in current}
        self.guest_rules = list(db.scalars(_current(
            select(GuestChargeRule).where(GuestChargeRule.resort_id == resort_id,
                                          GuestChargeRule.is_active.is_(True)),
            GuestChargeRule, as_of)))
        # 14 Dec 2026: what children pay by age (an extra bed per night; 0 = free)
        self.child_bands = sorted(db.scalars(_current(
            select(ChildAgeCharge).where(ChildAgeCharge.resort_id == resort_id, ChildAgeCharge.is_active.is_(True)),
            ChildAgeCharge, as_of)), key=lambda b: (b.age_from, b.id))

    def child_band(self, age: int) -> ChildAgeCharge | None:
        return next((b for b in self.child_bands if b.age_from <= age <= b.age_to), None)

    def root(self, special_id: int | None) -> int | None:
        """Special dates are versioned: a rule points at one version; match it to the version
        of the same special date that was current at `as_of`."""
        seen = set()
        while special_id is not None and self._parent.get(special_id) and special_id not in seen:
            seen.add(special_id)
            special_id = self._parent[special_id]
        return special_id

    def special_for(self, rule: PricingRule) -> SpecialDate | None:
        return self.specials.get(self.root(rule.special_date_id))

    def matches(self, rule: PricingRule, night: date) -> bool:
        return rule_matches(rule, night, self.special_for(rule))

    def rate_for(self, room_id: int | None, night: date) -> PricingRule | None:
        """Highest-priority matching rule. Equal priorities that can meet on one night are
        rejected when saved (B6.12.6, DB-023), so the choice never depends on row order."""
        found = [r for r in self.rules if r.room_id == room_id and self.matches(r, night)]
        return max(found, key=lambda r: (r.priority, r.id)) if found else None

    def guest_charge(self, guest_type: str, night: date) -> GuestChargeRule | None:
        def ok(r: GuestChargeRule) -> bool:
            return r.valid_from <= night and (r.valid_to is None or night <= r.valid_to)
        for t in (guest_type, "ANY"):
            found = [r for r in self.guest_rules if r.guest_type == t and ok(r)]
            if found:
                return max(found, key=lambda r: (r.valid_from, r.id))
        return None


def rule_matches(rule, night: date, special: SpecialDate | None) -> bool:
    if night < rule.valid_from or (rule.valid_to is not None and night > rule.valid_to):
        return False
    dow = pg_dow(night)
    t = rule.rule_type
    if t in ("BASE", "DATE_OVERRIDE"):
        return rule.day_of_week is None or dow == rule.day_of_week
    if t == "WEEKDAY":
        return dow == rule.day_of_week if rule.day_of_week is not None else dow not in WEEKEND_NIGHTS
    if t == "WEEKEND":
        return dow == rule.day_of_week if rule.day_of_week is not None else dow in WEEKEND_NIGHTS
    if t in ("SPECIAL_DATE", "SEASON"):
        return (special is not None and special.start_date <= night <= special.end_date
                and (rule.day_of_week is None or dow == rule.day_of_week))
    return False


def describe_rule(rule, special: SpecialDate | None = None) -> str:
    """Short label for a price line, e.g. 'weekday rate' or 'Christmas & New Year rate'."""
    if rule.rule_type in ("SPECIAL_DATE", "SEASON") and special is not None:
        return f"{special.label} rate"
    return {"WEEKDAY": "weekday rate", "WEEKEND": "weekend rate", "BASE": "standard rate",
            "DATE_OVERRIDE": rule.rule_name}.get(rule.rule_type, rule.rule_name)


@dataclass
class StayRequest:
    check_in: date
    check_out: date
    adults: int
    child_ages: list[int] = field(default_factory=list)
    room_ids: list[int] = field(default_factory=list)
    whole_resort: bool = False
    food: list = field(default_factory=list)        # meal choices (A8.3), validated and priced with the stay
    promo_code: str | None = None                   # D-34: guest's promo code
    discount_rule_id: int | None = None             # re-pricing a booking: keep its discount rule
    manual_discount_percent: Decimal | None = None  # D-34: staff manual discount (capped by configuration)
    manual_discount_reason: str | None = None
    manual_discount_flat: Decimal | None = None     # 18 Dec 2026: staff manual discount as a flat amount (₹)
    customer_mobile: str | None = None              # CR-4: a promo code for one number is checked against it
    existing_rooms: bool = False                    # re-pricing a booking: keep its rooms even in whole-property mode
    package: str | None = None                      # CR-8: "CORPORATE" = corporate day outing (whole villa, per person)


def active_rooms(db: Session, resort_id: int) -> list[Room]:
    return list(db.scalars(select(Room).where(Room.resort_id == resort_id, Room.is_active.is_(True))
                           .order_by(Room.sort_order, Room.id)))


def advance_for(cfg: ResortConfiguration, total: Decimal) -> Decimal:
    """CR-7: the advance is a flat amount, or a percentage of the total payable (rounded like the total).
    Never more than the total."""
    if cfg.advance_type == "PERCENT":
        amount = round_total(total * cfg.advance_amount / 100, cfg.rounding_rule)
    else:
        amount = cfg.advance_amount
    return money(min(amount, total))


def resolve_rooms(db: Session, resort_id: int, req: StayRequest,
                  cfg: ResortConfiguration | None = None) -> tuple[list[Room], bool]:
    rooms = active_rooms(db, resort_id)
    if not rooms:
        raise HTTPException(409, "No rooms are set up; bookings cannot be accepted")
    # CR-6: unless the configuration lets rooms separately, every new booking is for the whole property.
    if req.whole_resort or (cfg is not None and not cfg.rooms_bookable_separately and not req.existing_rooms):
        return rooms, True
    by_id = {r.id: r for r in rooms}
    if not req.room_ids:
        raise HTTPException(422, "Select the whole villa")
    unknown = [i for i in req.room_ids if i not in by_id]
    if unknown:
        raise HTTPException(422, f"Room(s) {unknown} do not exist or are not available for booking")
    chosen = [by_id[i] for i in dict.fromkeys(req.room_ids)]
    return chosen, len(chosen) == len(rooms)


def _local_now(resort: Resort) -> datetime:
    return datetime.now(ZoneInfo(resort.timezone))


def classify_guests(cfg: ResortConfiguration, adults: int, child_ages: list[int], pl: "PriceList | None" = None) -> dict:
    """A4: a 'child' entered with an age above child_max_age is counted as an adult (A16-29c).

    14 Dec 2026: with child age bands set (Villa & pricing), a child's band says what the child pays for an
    extra bed per night; a band charging 0 is free. A child no band covers (or with no bands at all) is free up
    to free_child_max_age and above it pays the CHILD extra-guest charge, as before."""
    guests = [{"guest_type": "ADULT", "age": None} for _ in range(adults)]
    guests += [{"guest_type": classify(a, cfg.child_max_age), "age": a} for a in child_ages]
    n_adults = sum(g["guest_type"] == "ADULT" for g in guests)
    kids = [g["age"] for g in guests if g["guest_type"] == "CHILD"]
    chargeable: list[dict] = []
    free = 0
    for a in kids:
        band = pl.child_band(a) if pl is not None else None
        if band is not None:
            if band.charge_per_night <= 0:
                free += 1
            else:
                chargeable.append({"age": a, "band": band})
        elif cfg.free_child_max_age is not None and a <= cfg.free_child_max_age:
            free += 1
        else:
            chargeable.append({"age": a, "band": None})
    return {"guests": guests, "adults": n_adults, "children": len(kids), "child_ages": kids,
            "free_children": free, "chargeable_children": len(chargeable), "chargeable": chargeable,
            "total": len(guests)}


def extra_guests(cfg: ResortConfiguration, g: dict, standard: int) -> tuple[int, list[dict]]:
    """Item 9 (decided): guests above the standard count pay per night for an extra bed. Adults take the
    standard places first; children of a chargeable age use the places left only if the administrator says
    children count towards the standard (children_count_in_standard). Free children never need an extra bed.
    The children charged most take the places left first, so the guest pays the least."""
    extra_adults = max(0, g["adults"] - standard)
    kids = sorted(g.get("chargeable") or [], key=lambda c: -(c["band"].charge_per_night if c["band"] else 0))
    if cfg.children_count_in_standard:
        left = max(0, standard - g["adults"])
        return extra_adults, kids[left:]
    return extra_adults, kids


def validate_stay(db: Session, resort: Resort, cfg: ResortConfiguration, req: StayRequest,
                  rooms: list[Room], g: dict, errors: list[str], booking_window: bool = True,
                  whole: bool = False) -> None:
    if req.check_out <= req.check_in:
        raise HTTPException(422, {"message": "Check-out date must be after the check-in date",
                                  "errors": ["Check-out date must be after the check-in date"]})
    nights = (req.check_out - req.check_in).days
    now_local = _local_now(resort)
    today = now_local.date()
    if req.check_in < today:
        errors.append("Check-in date is in the past")
    if req.check_in == today and cfg.same_day_booking_cutoff and now_local.time() > cfg.same_day_booking_cutoff:
        errors.append(f"Same-day bookings close at {cfg.same_day_booking_cutoff.strftime('%H:%M')}")
    if booking_window and cfg.max_advance_booking_days and (req.check_in - today).days > cfg.max_advance_booking_days:
        errors.append(f"Bookings can be made at most {cfg.max_advance_booking_days} days ahead")
    if cfg.min_nights and nights < cfg.min_nights:
        errors.append(f"Minimum stay is {cfg.min_nights} night(s)")
    if cfg.max_nights and nights > cfg.max_nights:
        errors.append(f"Maximum stay is {cfg.max_nights} night(s)")
    if g["adults"] < 1:
        errors.append("At least one adult is required")
    if whole and resort.whole_property_capacity:
        # CR-1: the administrator's capacity for the whole property replaces the sum of the rooms.
        if g["total"] > resort.whole_property_capacity:
            errors.append(f"Total guests {g['total']} exceeds the {resort.whole_property_capacity} guests that the "
                          f"whole {resort.property_type.lower()} can hold")
    else:
        capacity = sum(r.max_guests for r in rooms)
        if g["total"] > capacity:
            # 9 Dec 2026: the whole villa is not named by its rooms
            names = f"the whole {resort.property_type.lower()}" if whole else ", ".join(r.room_name for r in rooms)
            errors.append(f"Total guests {g['total']} exceeds the {capacity} guests that {names} can hold")
    if g["total"] > cfg.max_total_guests:
        errors.append(f"Total guests {g['total']} exceeds the maximum of {cfg.max_total_guests}")
    if cfg.max_adults is not None and g["adults"] > cfg.max_adults:
        errors.append(f"Adults {g['adults']} exceeds the maximum of {cfg.max_adults}")
    if cfg.max_children is not None and g["children"] > cfg.max_children:
        errors.append(f"Children {g['children']} exceeds the maximum of {cfg.max_children}")
    if cfg.min_total_guests is not None and g["total"] < cfg.min_total_guests:
        errors.append(f"Total guests {g['total']} is below the minimum of {cfg.min_total_guests}")


def _taxes_for(tax_rules: list[TaxRule], night: date, category: str, unit_value: Decimal) -> list[TaxRule]:
    return [t for t in tax_rules
            if t.is_active and t.valid_from <= night and (t.valid_to is None or night <= t.valid_to)
            and t.applies_to in (category, "ALL")
            and (t.taxable_value_min is None or unit_value >= t.taxable_value_min)
            and (t.taxable_value_max is None or unit_value <= t.taxable_value_max)]


def service_tax(db: Session, resort_id: int, cfg: ResortConfiguration, on: date, amount: Decimal) -> tuple[Decimal, list]:
    """Tax on a service charge (date-change fee, early check-in, late check-out). Decided 29 Nov 2026:
    configurable - when `service_charges_taxable` is on, the tax rules that apply to SERVICE are used."""
    if not cfg.gst_enabled or not cfg.service_charges_taxable or amount <= 0:   # 9 Dec 2026: GST switched off
        return Decimal(0), []
    rules = [t for t in _taxes_for(list(db.scalars(select(TaxRule).where(TaxRule.resort_id == resort_id))),
                                   on, "SERVICE", amount) if t.applies_to == "SERVICE"]
    if not rules:   # 9 Dec 2026: no tax rule = no tax; the charge is still made
        return Decimal(0), []
    detail = [{"tax_rule_id": t.id, "tax_name": t.tax_name, "rate": str(t.tax_rate),
               "amount": str(money(amount * t.tax_rate / 100)), "sac_code": t.sac_code} for t in rules]
    return sum((Decimal(d["amount"]) for d in detail), Decimal(0)), detail


def balance_due(resort: Resort, cfg: ResortConfiguration, check_in: date) -> tuple[datetime | None, str | None]:
    t = cfg.balance_deadline_type
    if t is None:
        return None, "Balance payment deadline is not set yet (open item 3)"
    tz = ZoneInfo(resort.timezone)
    arrive = datetime.combine(check_in, cfg.check_in_time, tz)
    if t == "IMMEDIATE":
        return datetime.now(timezone.utc), None
    if t == "HOURS_BEFORE_CHECKIN":
        return arrive - timedelta(hours=cfg.balance_deadline_value or 0), None
    if t == "DAYS_BEFORE_CHECKIN":
        return arrive - timedelta(days=cfg.balance_deadline_value or 0), None
    return None, "Balance deadline is set per booking (CUSTOM)"


def build_quote(db: Session, resort: Resort, req: StayRequest, as_of: datetime | None = None, *,
                override_rates: dict | None = None, collect_missing: bool = False,
                booking_window: bool = True) -> dict:
    """Validate a stay and price it. Raises 422 listing every rule the request breaks.

    Date changes (B8.5) price from the price list `as_of` the original booking. A night with no rate
    then is not guessed (D-17l, decided 29 Nov 2026): it is reported in `missing_rates` when
    `collect_missing` is set, and priced only from a rate the administrator enters (`override_rates`,
    keyed "<room id or WHOLE>:<YYYY-MM-DD>")."""
    override_rates = override_rates or {}
    missing: list[dict] = []
    as_of = as_of or datetime.now(timezone.utc)
    if req.package == CORPORATE:
        return corporate_quote(db, resort, req, as_of, booking_window=booking_window)
    if req.package is not None:
        raise HTTPException(422, f"Unknown package {req.package}")
    if req.check_out <= req.check_in:
        validate_stay(db, resort, None, req, [], {}, [])  # raises the date error
    cfg = effective_config(db, resort.id, req.check_in)
    rooms, whole = resolve_rooms(db, resort.id, req, cfg)
    pl = PriceList(db, resort.id, as_of)
    g = classify_guests(cfg, req.adults, req.child_ages, pl)
    errors: list[str] = []
    validate_stay(db, resort, cfg, req, rooms, g, errors, booking_window, whole=whole)

    # 9 Dec 2026: with GST switched off in the configuration no tax rule is applied (and none is needed).
    tax_rules = list(db.scalars(select(TaxRule).where(TaxRule.resort_id == resort.id))) if cfg.gst_enabled else []
    # 9 Dec 2026: a booking is allowed without any tax rule; a line no rule applies to is not taxed.
    nights = nights_of(req.check_in, req.check_out)
    lines: list[dict] = []
    nightly: list[dict] = []
    min_nights_needed = 0
    whole_std = cfg.standard_guest_count or sum(r.standard_guest_count or r.max_guests for r in rooms)
    rooms_std = sum(r.standard_guest_count or r.max_guests for r in rooms)
    extra_summary = None
    per_night: list[tuple] = []

    for night in nights:
        night_lines: list[dict] = []
        package = pl.rate_for(None, night) if whole else None
        if package is not None:
            standard = whole_std
            min_nights_needed = max(min_nights_needed, package.min_nights or 0)
            night_lines.append(_line(night, "WHOLE_RESORT_NIGHT", f"Whole {resort.property_type.lower()} – {describe_rule(package, pl.special_for(package))}",
                                     None, 1, package.nightly_rate, package.id))
        else:
            standard = rooms_std
            for room in rooms:
                rule = pl.rate_for(room.id, night)
                if rule is None:
                    key = f"{room.id}:{night.isoformat()}"
                    if key in override_rates:
                        night_lines.append(_line(night, "ROOM_NIGHT",
                                                 f"{room.room_name} – rate entered by the administrator",
                                                 room.id, 1, Decimal(str(override_rates[key])), None))
                    elif collect_missing:
                        missing.append({"key": key, "room_id": room.id, "room": room.room_name,
                                        "date": night.isoformat()})
                    else:
                        errors.append(f"No rate is set for {room.room_name} on {night.isoformat()}")
                    continue
                min_nights_needed = max(min_nights_needed, rule.min_nights or 0)
                night_lines.append(_line(night, "ROOM_NIGHT", f"{room.room_name} – {describe_rule(rule, pl.special_for(rule))}",
                                         room.id, 1, rule.nightly_rate, rule.id))
        ea, extra_kids = extra_guests(cfg, g, standard)
        extra_summary = {"standard_guest_count": standard, "extra_adults": ea, "extra_children": len(extra_kids),
                         "extra_beds": ea + len(extra_kids)}
        above = f"above standard occupancy of {standard}"
        if ea > 0:
            rule = pl.guest_charge("ADULT", night)
            if rule is None:
                errors.append(f"No extra-bed charge is set for adults on {night.isoformat()}")
            else:
                qty = max(0, ea - (rule.included_guest_count or 0))
                if qty:
                    night_lines.append(_line(night, "EXTRA_ADULT", f"Extra bed – adult × {qty} {above}",
                                             None, qty, rule.charge_per_guest, None))
        banded: dict[int, list] = {}
        unbanded = 0
        for c in extra_kids:
            if c["band"] is not None:
                banded.setdefault(c["band"].id, []).append(c)
            else:
                unbanded += 1
        for kids in banded.values():         # 14 Dec 2026: the child's age band sets the charge
            band = kids[0]["band"]
            ages = band.label or (f"age {band.age_from}" if band.age_from == band.age_to
                                  else f"age {band.age_from}–{band.age_to}")
            night_lines.append(_line(night, "EXTRA_CHILD", f"Extra bed – child ({ages}) × {len(kids)} {above}",
                                     None, len(kids), band.charge_per_night, None))
        if unbanded:
            rule = pl.guest_charge("CHILD", night)
            if rule is None:
                errors.append(f"No extra-bed charge is set for children on {night.isoformat()}")
            else:
                qty = max(0, unbanded - (rule.included_guest_count or 0))
                if qty:
                    night_lines.append(_line(night, "EXTRA_CHILD", f"Extra bed – child × {qty} {above}",
                                             None, qty, rule.charge_per_guest, None))
        per_night.append((night, night_lines, package))

    # D-34: one discount on the stay charges (rooms and extra guests), before tax; food is not discounted.
    stay_value = sum((ln["line_total"] for _, nl, _ in per_night for ln in nl), Decimal(0))
    from app.services.discounts import choose as choose_discount
    discount = choose_discount(db, resort.id, cfg, check_in=req.check_in, nights=len(nights), stay_value=stay_value,
                               promo_code=req.promo_code, rule_id=req.discount_rule_id,
                               manual_percent=req.manual_discount_percent, manual_flat=req.manual_discount_flat, errors=errors,
                               mobile=req.customer_mobile, today=_local_now(resort).date())
    all_stay_lines = [ln for _, nl, _ in per_night for ln in nl]
    for ln in all_stay_lines:
        ln["discount_amount"] = Decimal(0)
    if discount:
        left = discount["amount"]
        for i, ln in enumerate(all_stay_lines):     # share the discount over the lines; the last takes the rest
            cut = left if i == len(all_stay_lines) - 1 else min(left, money(ln["line_total"] * discount["amount"] / stay_value))
            cut = min(cut, ln["line_total"])
            ln["discount_amount"], ln["line_total"] = cut, ln["line_total"] - cut
            left -= cut

    for night, night_lines, package in per_night:
        # Tax band is chosen on the value per room per night, after any discount (B6.12.6 "tax bands").
        night_value = sum((ln["line_total"] for ln in night_lines), Decimal(0))
        unit_value = money(night_value / len(rooms))
        for ln in night_lines:
            category = "ACCOMMODATION" if ln["line_type"] in ACCOMMODATION_LINES else "GUEST_CHARGE"
            applicable = _taxes_for(tax_rules, night, category, unit_value)
            detail = [{"tax_rule_id": t.id, "tax_name": t.tax_name, "rate": t.tax_rate,
                       "amount": money(ln["line_total"] * t.tax_rate / 100), "sac_code": t.sac_code}
                      for t in applicable]
            ln["tax_detail"] = detail
            ln["tax_amount"] = sum((d["amount"] for d in detail), Decimal(0))
            ln["tax_band_value"] = unit_value
        lines += night_lines
        nightly.append({"date": night, "day": DAY_NAMES[pg_dow(night)],
                        "accommodation": sum((ln["line_total"] for ln in night_lines
                                              if ln["line_type"] in ACCOMMODATION_LINES), Decimal(0)),
                        "extra_guests": sum((ln["line_total"] for ln in night_lines
                                             if ln["line_type"].startswith("EXTRA_")), Decimal(0)),
                        "tax": sum((ln["tax_amount"] for ln in night_lines), Decimal(0)),
                        "per_room_value": unit_value,
                        "package": package is not None})
    food_lines_ = []
    if req.food:
        from app.services.food import food_lines
        food_lines_, food_errors = food_lines(db, resort, req.check_in, req.check_out, g["total"], req.food, as_of)
        errors += food_errors
        lines += food_lines_
    if min_nights_needed and len(nights) < min_nights_needed:
        errors.append(f"These dates need a minimum stay of {min_nights_needed} nights")
    if errors:
        raise HTTPException(422, {"message": errors[0], "errors": errors})

    subtotal = sum((ln["line_total"] for ln in lines), Decimal(0))
    tax_total = sum((ln["tax_amount"] for ln in lines), Decimal(0))
    gross = subtotal + tax_total
    total = round_total(gross, cfg.rounding_rule)
    advance = advance_for(cfg, total)
    due_at, due_note = balance_due(resort, cfg, req.check_in)
    tax_summary: dict[tuple, dict] = {}
    for ln in lines:
        for d in ln["tax_detail"]:
            k = (d["tax_name"], d["rate"])
            tax_summary.setdefault(k, {"tax_name": d["tax_name"], "rate": d["rate"], "amount": Decimal(0)})
            tax_summary[k]["amount"] += d["amount"]
    quoted_at = datetime.now(timezone.utc)
    return {
        "check_in": req.check_in, "check_out": req.check_out, "nights": len(nights),
        "check_in_time": cfg.check_in_time, "check_out_time": cfg.check_out_time,
        "whole_resort": whole,
        "rooms": [{"id": r.id, "code": r.room_code, "name": r.room_name, "max_guests": r.max_guests,
                   "standard_guest_count": r.standard_guest_count} for r in rooms],
        "guests": {k: g[k] for k in ("adults", "children", "child_ages", "free_children", "total")},
        "guest_list": g["guests"],
        "occupancy": extra_summary,
        "lines": lines, "nightly": nightly,
        "subtotal": subtotal, "discount_total": discount["amount"] if discount else Decimal(0), "discount": discount,
        "stay_value_before_discount": stay_value, "tax_total": tax_total,
        "total_before_rounding": gross, "rounding_adjustment": total - gross, "rounding_rule": cfg.rounding_rule,
        "total": total, "tax_mode": "EXCLUSIVE", "tax_summary": list(tax_summary.values()),
        "food_total": sum((ln["line_total"] for ln in food_lines_), Decimal(0)),
        "payment_options": {
            "ADVANCE": {"pay_now": advance, "balance": total - advance, "non_refundable": advance},
            "FULL": {"pay_now": total, "balance": Decimal(0), "non_refundable": advance},
        },
        "advance_amount": advance, "non_refundable_amount": advance,
        "advance_rule": {"type": cfg.advance_type, "value": cfg.advance_amount},
        "rooms_bookable_separately": cfg.rooms_bookable_separately,
        "balance_due_at": due_at, "balance_note": due_note,
        "configuration_id": cfg.id, "price_list_as_of": as_of, "quoted_at": quoted_at,
        "missing_rates": missing,
        "valid_until": quoted_at + timedelta(minutes=cfg.quote_validity_minutes),
    }


CORPORATE = "CORPORATE"


def corporate_quote(db: Session, resort: Resort, req: StayRequest, as_of: datetime, *,
                    booking_window: bool = True) -> dict:
    """CR-8 (8 Dec 2026): corporate day outing. The whole villa for one day (stored as check-in D, check-out D + 1
    so the day is blocked like a night), priced per person with food included, at the package's own times.
    Taxed by the tax rules for CORPORATE if there are any, otherwise by the general (ALL) rules, banded on the
    price per person after any discount."""
    req.check_out = req.check_in + timedelta(days=1)
    cfg = effective_config(db, resort.id, req.check_in)
    if not cfg.corporate_enabled:
        raise HTTPException(422, {"message": "The corporate package is not offered at the moment",
                                  "errors": ["The corporate package is not offered at the moment"]})
    if req.food:
        raise HTTPException(422, {"message": "Food is included in the corporate package",
                                  "errors": ["Food is included in the corporate package"]})
    rooms = active_rooms(db, resort.id)
    if not rooms:
        raise HTTPException(409, "No rooms are set up; bookings cannot be accepted")
    persons = req.adults + len(req.child_ages)
    errors: list[str] = []
    now_local = _local_now(resort)
    today = now_local.date()
    if req.check_in < today:
        errors.append("The outing date is in the past")
    if req.check_in == today and now_local.time() >= cfg.corporate_check_in_time:
        errors.append(f"Same-day corporate bookings close at {cfg.corporate_check_in_time.strftime('%H:%M')}")
    if booking_window and cfg.max_advance_booking_days and (req.check_in - today).days > cfg.max_advance_booking_days:
        errors.append(f"Bookings can be made at most {cfg.max_advance_booking_days} days ahead")
    if req.adults < 1:
        errors.append("At least one adult is required")
    if persons < cfg.corporate_min_persons:
        errors.append(f"The corporate package is for at least {cfg.corporate_min_persons} persons")
    if persons > cfg.corporate_max_persons:
        errors.append(f"The corporate package is for at most {cfg.corporate_max_persons} persons")
    line = _line(req.check_in, "CORPORATE_PERSON",
                 f"Corporate day outing – {persons} person{'s' if persons != 1 else ''} × "
                 f"{_inr(cfg.corporate_rate_per_person)} (food included)",
                 None, persons, cfg.corporate_rate_per_person, None)
    stay_value = line["line_total"]
    from app.services.discounts import choose as choose_discount
    discount = choose_discount(db, resort.id, cfg, check_in=req.check_in, nights=1, stay_value=stay_value,
                               promo_code=req.promo_code, rule_id=req.discount_rule_id,
                               manual_percent=req.manual_discount_percent, manual_flat=req.manual_discount_flat, errors=errors,
                               mobile=req.customer_mobile, today=today)
    line["discount_amount"] = Decimal(0)
    if discount:
        line["discount_amount"] = min(discount["amount"], line["line_total"])
        line["line_total"] -= line["discount_amount"]
    tax_rules = list(db.scalars(select(TaxRule).where(TaxRule.resort_id == resort.id))) if cfg.gst_enabled else []
    per_person = money(line["line_total"] / persons) if persons else Decimal(0)
    applicable = _taxes_for(tax_rules, req.check_in, "CORPORATE", per_person)
    # Rules made for the corporate package replace the general (ALL) rules, so nothing is taxed twice.
    applicable = [t for t in applicable if t.applies_to == "CORPORATE"] or applicable
    # 9 Dec 2026: no tax rule for the corporate package = no tax (the booking is still allowed).
    if errors:
        raise HTTPException(422, {"message": errors[0], "errors": errors})
    line["tax_detail"] = [{"tax_rule_id": t.id, "tax_name": t.tax_name, "rate": t.tax_rate,
                           "amount": money(line["line_total"] * t.tax_rate / 100), "sac_code": t.sac_code}
                          for t in applicable]
    line["tax_amount"] = sum((d["amount"] for d in line["tax_detail"]), Decimal(0))
    line["tax_band_value"] = per_person
    subtotal, tax_total = line["line_total"], line["tax_amount"]
    gross = subtotal + tax_total
    total = round_total(gross, cfg.rounding_rule)
    advance = advance_for(cfg, total)
    due_at, due_note = balance_due(resort, cfg, req.check_in)
    quoted_at = datetime.now(timezone.utc)
    g = {"adults": req.adults, "children": len(req.child_ages), "child_ages": list(req.child_ages),
         "free_children": 0, "total": persons}
    return {
        "package": CORPORATE,
        "outing": {"date": req.check_in, "start": cfg.corporate_check_in_time, "end": cfg.corporate_check_out_time,
                   "persons": persons, "rate_per_person": cfg.corporate_rate_per_person,
                   "min_persons": cfg.corporate_min_persons, "max_persons": cfg.corporate_max_persons,
                   "alcohol_policy": cfg.corporate_alcohol_policy},
        "check_in": req.check_in, "check_out": req.check_out, "nights": 1,
        "check_in_time": cfg.corporate_check_in_time, "check_out_time": cfg.corporate_check_out_time,
        "whole_resort": True,
        "rooms": [{"id": r.id, "code": r.room_code, "name": r.room_name, "max_guests": r.max_guests,
                   "standard_guest_count": r.standard_guest_count} for r in rooms],
        "guests": g,
        "guest_list": [{"guest_type": "ADULT", "age": None} for _ in range(req.adults)]
                      + [{"guest_type": "CHILD", "age": a} for a in req.child_ages],
        "occupancy": None,
        "lines": [line], "nightly": [],
        "subtotal": subtotal, "discount_total": discount["amount"] if discount else Decimal(0), "discount": discount,
        "stay_value_before_discount": stay_value, "tax_total": tax_total,
        "total_before_rounding": gross, "rounding_adjustment": total - gross, "rounding_rule": cfg.rounding_rule,
        "total": total, "tax_mode": "EXCLUSIVE",
        "tax_summary": [{"tax_name": d["tax_name"], "rate": d["rate"], "amount": d["amount"]} for d in line["tax_detail"]],
        "food_total": Decimal(0),
        "payment_options": {
            "ADVANCE": {"pay_now": advance, "balance": total - advance, "non_refundable": advance},
            "FULL": {"pay_now": total, "balance": Decimal(0), "non_refundable": advance},
        },
        "advance_amount": advance, "non_refundable_amount": advance,
        "advance_rule": {"type": cfg.advance_type, "value": cfg.advance_amount},
        "rooms_bookable_separately": cfg.rooms_bookable_separately,
        "balance_due_at": due_at, "balance_note": due_note,
        "configuration_id": cfg.id, "price_list_as_of": as_of, "quoted_at": quoted_at,
        "missing_rates": [],
        "valid_until": quoted_at + timedelta(minutes=cfg.quote_validity_minutes),
    }


def _inr(amount: Decimal) -> str:
    from app.services.terms_service import fmt_inr
    return fmt_inr(amount)


def _line(night: date, line_type: str, description: str, room_id: int | None, qty: int,
          unit: Decimal, rule_id: int | None) -> dict:
    return {"service_date": night, "line_type": line_type, "description": description[:200],
            "room_id": room_id, "quantity": Decimal(qty), "unit_amount": money(unit),
            "line_total": money(unit * qty), "source_rule_id": rule_id}


# ---------------------------------------------------------------- admin-side validation

def rule_window(rule, special: SpecialDate | None) -> tuple[date, date | None]:
    start, end = rule.valid_from, rule.valid_to
    if rule.rule_type in ("SPECIAL_DATE", "SEASON") and special is not None:
        start = max(start, special.start_date)
        end = special.end_date if end is None else min(end, special.end_date)
    return start, end


def first_shared_night(a, sa, b, sb) -> date | None:
    """First night on which both rules would apply, or None. Day-of-week patterns repeat
    weekly, so checking the first seven nights of the shared window is enough."""
    s1, e1 = rule_window(a, sa)
    s2, e2 = rule_window(b, sb)
    start = max(s1, s2)
    ends = [e for e in (e1, e2) if e is not None]
    end = min(ends) if ends else None
    if end is not None and end < start:
        return None
    last = start + timedelta(days=6) if end is None else min(end, start + timedelta(days=6))
    d = start
    while d <= last:
        if rule_matches(a, d, sa) and rule_matches(b, d, sb):
            return d
        d += timedelta(days=1)
    return None

