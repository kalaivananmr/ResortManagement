"""Discounts (A9.1, B6.12.11) with decision D-34 (28 Nov 2026): discounts are included, and the administrator sets
the maximum percentage for each discount.

Three sources, at most one per booking (the larger one wins):
- PROMO_CODE rules: the guest (or staff) enters a code;
- AUTOMATIC rules: offers applied without a code (for example a long stay of 5+ nights);
- a staff MANUAL discount on a phone or walk-in booking, up to `manual_discount_max_percent` (configuration).
  18 Dec 2026: staff enter it as a percentage ("10%") or a flat amount ("1000"); a flat amount is capped the same
  way, as a share of the stay charges.
A discount reduces the stay charges (rooms and extra guests) before tax; food is not discounted. Every rule is
capped at its `max_percent` of the stay charges. The booking keeps the rule and the amount in its price snapshot;
a date or guest change re-applies the same rule (even if it has since ended) to the new stay.

CR-4 (1 Dec 2026): a promo code can belong to one mobile number (generated for that guest from the number) and
can have an expiry date. A code for a mobile number works only on a booking for that number; a code past its
expiry date (resort's local date) gives no discount. A quote made before the guest's number is known shows
the discount provisionally; it is checked against the verified number when the dates are held.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime
from zoneinfo import ZoneInfo
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.services.audit import write_audit

ACTIVE_BOOKING = ("PENDING_PAYMENT", "CONFIRMED", "CHECKED_IN", "CHECKED_OUT")


def pct(x: Decimal) -> str:
    """10.00 -> '10', 7.50 -> '7.5'."""
    return f"{Decimal(x):f}".rstrip("0").rstrip(".") if "." in f"{Decimal(x):f}" else f"{Decimal(x):f}"


def money(x) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _rule(db: Session, where: str, params: dict):
    return db.execute(text("SELECT * FROM resort_app.discount_rules WHERE " + where), params).first()


def _uses(db: Session, rule_id: int) -> int:
    return db.execute(text("SELECT count(*) FROM resort_app.bookings WHERE discount_rule_id = :r "
                           "AND status::text = ANY(:s)"), {"r": rule_id, "s": list(ACTIVE_BOOKING)}).scalar()


def _today() -> date:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def _why_not(db: Session, rule, check_in: date, nights: int, today: date | None = None,
             mobile: str | None = None) -> str | None:
    if not rule.is_active:
        return "is not active"
    if rule.expires_on and (today or _today()) > rule.expires_on:
        return f"expired on {rule.expires_on:%d %b %Y}"
    if rule.customer_mobile_e164 and mobile and mobile != rule.customer_mobile_e164:
        return "was issued for a different mobile number"
    if check_in < rule.valid_from or (rule.valid_to and check_in > rule.valid_to):
        return "is not valid for these dates"
    if rule.min_nights and nights < rule.min_nights:
        return f"needs a stay of at least {rule.min_nights} nights"
    if rule.max_uses and _uses(db, rule.id) >= rule.max_uses:
        return "has been fully used"
    return None


def amount_for(rule, stay_value: Decimal) -> Decimal:
    raw = stay_value * rule.value / 100 if rule.discount_type == "PERCENT" else Decimal(rule.value)
    return money(min(raw, stay_value * rule.max_percent / 100, stay_value))


def choose(db: Session, resort_id: int, cfg, *, check_in: date, nights: int, stay_value: Decimal,
           promo_code: str | None, rule_id: int | None, manual_percent: Decimal | None,
           errors: list[str], mobile: str | None = None, today: date | None = None,
           manual_flat: Decimal | None = None) -> dict | None:
    """The discount for this stay, or None. Problems are added to `errors` (the quote is then refused)."""
    if stay_value <= 0:
        return None
    options: list[dict] = []
    if rule_id:                                   # re-pricing a booking: keep its discount (snapshot)
        r = _rule(db, "id = :i", {"i": rule_id})
        if r:
            options.append({"source": r.kind, "rule_id": r.id, "code": r.code, "name": r.rule_name,
                            "amount": amount_for(r, stay_value)})
    else:
        if promo_code and promo_code.strip():
            r = _rule(db, "resort_id = :r AND upper(code) = upper(:c)", {"r": resort_id, "c": promo_code.strip()})
            why = "does not exist" if r is None else _why_not(db, r, check_in, nights, today, mobile)
            if why:
                errors.append(f"Promo code {promo_code.strip().upper()} {why}")
            else:
                options.append({"source": "PROMO_CODE", "rule_id": r.id, "code": r.code, "name": r.rule_name,
                                "amount": amount_for(r, stay_value),
                                # CR-4: issued for one number; not yet checked when the number is unknown
                                "mobile_bound": bool(r.customer_mobile_e164),
                                "mobile_checked": bool(r.customer_mobile_e164 and mobile),
                                "expires_on": r.expires_on})
        for r in db.execute(text("SELECT * FROM resort_app.discount_rules WHERE resort_id = :r AND kind = 'AUTOMATIC' "
                                 "AND is_active"), {"r": resort_id}):
            if _why_not(db, r, check_in, nights, today) is None:
                options.append({"source": "AUTOMATIC", "rule_id": r.id, "code": None, "name": r.rule_name,
                                "amount": amount_for(r, stay_value)})
    if manual_percent or manual_flat:
        cap = cfg.manual_discount_max_percent
        if cap is None:
            errors.append("Manual discounts are switched off (administrator setting)")
        elif manual_flat:
            from app.services.terms_service import fmt_inr
            limit = money(stay_value * cap / 100)
            if manual_flat > limit:
                errors.append(f"A manual discount can be at most {pct(cap)}% of the stay charges, "
                              f"{fmt_inr(limit)} here (administrator setting)")
            else:
                share = (Decimal(manual_flat) * 100 / stay_value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                options.append({"source": "MANUAL", "rule_id": None, "code": None,
                                "name": f"Manual discount {fmt_inr(manual_flat)}", "amount": money(manual_flat),
                                "percent": max(min(share, Decimal(100)), Decimal("0.01")), "flat": money(manual_flat)})
        elif manual_percent > cap:
            errors.append(f"A manual discount can be at most {pct(cap)}% (administrator setting)")
        else:
            options.append({"source": "MANUAL", "rule_id": None, "code": None, "name": f"Manual discount {pct(manual_percent)}%",
                            "amount": money(stay_value * manual_percent / 100), "percent": manual_percent})
    options = [o for o in options if o["amount"] > 0]
    if not options:
        return None
    best = max(options, key=lambda o: o["amount"])
    best["percent_of_stay"] = money(best["amount"] * 100 / stay_value)
    return best


# ---------------------------------------------------------------- administration

class DiscountIn(BaseModel):
    rule_name: str = Field(min_length=2, max_length=120)
    kind: str = Field(pattern="^(PROMO_CODE|AUTOMATIC)$")
    code: str | None = Field(default=None, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    discount_type: str = Field(pattern="^(PERCENT|FIXED)$")
    value: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    max_percent: Decimal = Field(gt=0, le=100, max_digits=5, decimal_places=2)
    min_nights: int | None = Field(default=None, gt=0, le=60)
    valid_from: date
    valid_to: date | None = None
    max_uses: int | None = Field(default=None, gt=0)
    is_active: bool = True
    customer_mobile: str | None = Field(default=None, max_length=20)   # CR-4: code only for this number
    expires_on: date | None = None                                     # CR-4: last day the code can be used

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "PROMO_CODE" and not self.code:
            raise ValueError("A promo code is needed")
        if self.kind == "AUTOMATIC" and self.code:
            raise ValueError("An automatic offer has no code")
        if self.discount_type == "PERCENT" and self.value > self.max_percent:
            raise ValueError(f"The discount ({self.value}%) is above its maximum ({self.max_percent}%) (D-34)")
        if self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("The end date is before the start date")
        if self.customer_mobile and self.kind != "PROMO_CODE":
            raise ValueError("Only a promo code can be for one mobile number")
        return self


class GenerateIn(BaseModel):
    """CR-4: a code made for one guest's mobile number."""
    mobile: str = Field(min_length=8, max_length=20)
    rule_name: str | None = Field(default=None, max_length=120)
    discount_type: str = Field(default="PERCENT", pattern="^(PERCENT|FIXED)$")
    value: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    max_percent: Decimal = Field(gt=0, le=100, max_digits=5, decimal_places=2)
    expires_on: date
    min_nights: int | None = Field(default=None, gt=0, le=60)
    max_uses: int | None = Field(default=1, gt=0)
    send_sms: bool = False


def list_rules(db: Session, resort: Resort) -> list[dict]:
    return [dict(r._mapping) for r in db.execute(text("""
        SELECT d.*, (SELECT count(*) FROM resort_app.bookings b WHERE b.discount_rule_id = d.id
                      AND b.status::text = ANY(:s)) AS uses,
               (SELECT COALESCE(sum(b.discount_amount), 0) FROM resort_app.bookings b WHERE b.discount_rule_id = d.id
                      AND b.status::text = ANY(:s)) AS given
          FROM resort_app.discount_rules d WHERE d.resort_id = :r ORDER BY d.is_active DESC, d.id"""),
        {"r": resort.id, "s": list(ACTIVE_BOOKING)})]


def save_rule(db: Session, resort: Resort, body: DiscountIn, actor: int, rid: int | None = None,
              generated: bool = False) -> dict:
    from app.services.otp import normalise_mobile
    vals = {**body.model_dump(), "code": body.code.upper() if body.code else None, "r": resort.id, "u": actor, "id": rid,
            "customer_mobile": normalise_mobile(body.customer_mobile) if body.customer_mobile else None,
            "g": generated}
    dup = _rule(db, "resort_id = :r AND upper(code) = upper(:c) AND (CAST(:id AS bigint) IS NULL OR id <> :id)",
                {"r": resort.id, "c": vals["code"], "id": rid}) if vals["code"] else None
    if dup:
        raise HTTPException(409, f"Promo code {vals['code']} already exists")
    before = None
    if rid is None:
        rid = db.execute(text(
            "INSERT INTO resort_app.discount_rules (resort_id, rule_name, kind, code, discount_type, value, max_percent, "
            "min_nights, valid_from, valid_to, max_uses, is_active, created_by_user_id, customer_mobile_e164, expires_on, "
            "generated) VALUES (:r, :rule_name, :kind, :code, :discount_type, :value, :max_percent, :min_nights, "
            ":valid_from, :valid_to, :max_uses, :is_active, :u, :customer_mobile, :expires_on, :g) "
            "RETURNING id"), vals).scalar()
    else:
        old = _rule(db, "id = :id AND resort_id = :r", vals)
        if old is None:
            raise HTTPException(404, "Discount not found")
        before = {k: str(v) for k, v in old._mapping.items() if k in body.model_fields}
        before["customer_mobile"], before["expires_on"] = str(old.customer_mobile_e164), str(old.expires_on)
        db.execute(text(
            "UPDATE resort_app.discount_rules SET rule_name = :rule_name, kind = :kind, code = :code, "
            "discount_type = :discount_type, value = :value, max_percent = :max_percent, min_nights = :min_nights, "
            "valid_from = :valid_from, valid_to = :valid_to, max_uses = :max_uses, is_active = :is_active, "
            "customer_mobile_e164 = :customer_mobile, expires_on = :expires_on, updated_at = now() WHERE id = :id"), vals)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="discount_rules", entity_id=rid,
                action="CREATE" if before is None else "UPDATE", before=before,
                after={**{k: str(v) for k, v in body.model_dump().items()},
                       "customer_mobile": str(vals["customer_mobile"]), "generated": generated})
    return next(x for x in list_rules(db, resort) if x["id"] == rid)


CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # no 0/O or 1/I, so the code is easy to read out


def new_code_for(db: Session, resort: Resort, mobile_e164: str) -> str:
    """A code made from the guest's mobile number: last 4 digits and 4 random letters/digits, e.g. M3210-K7QP."""
    for _ in range(20):
        code = f"M{mobile_e164[-4:]}-{''.join(secrets.choice(CODE_CHARS) for _ in range(4))}"
        if _rule(db, "resort_id = :r AND upper(code) = :c", {"r": resort.id, "c": code}) is None:
            return code
    raise HTTPException(409, "Could not make a unique code; try again")


def generate(db: Session, resort: Resort, body: GenerateIn, actor: int) -> dict:
    from app.services import messaging
    from app.services.otp import normalise_mobile
    mobile = normalise_mobile(body.mobile)
    today = _today()
    if body.expires_on < today:
        raise HTTPException(422, "The expiry date has already passed")
    if body.discount_type == "PERCENT" and body.value > body.max_percent:
        raise HTTPException(422, f"The discount ({body.value}%) is above its maximum ({body.max_percent}%) (D-34)")
    code = new_code_for(db, resort, mobile)
    rule = save_rule(db, resort, DiscountIn(
        rule_name=body.rule_name or f"Code for mobile ending {mobile[-4:]}", kind="PROMO_CODE", code=code,
        discount_type=body.discount_type, value=body.value, max_percent=body.max_percent, min_nights=body.min_nights,
        valid_from=today, valid_to=None, max_uses=body.max_uses, is_active=True, customer_mobile=mobile,
        expires_on=body.expires_on), actor, generated=True)
    if body.send_sms:
        what = f"{pct(body.value)}%" if body.discount_type == "PERCENT" else f"Rs {money(body.value)}"
        messaging.queue(db, resort_id=resort.id, event_code="DISCOUNT_CODE", channel="SMS", to=mobile,
                        body=f"{resort.name}: your discount code {code} gives {what} off your stay. Use it when booking "
                             f"with this mobile number, by {body.expires_on:%d %b %Y}.",
                        dedupe_key=f"discount:{rule['id']}:SMS")
    return rule
