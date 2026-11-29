"""Discounts (A9.1, B6.12.11) with decision D-34 (28 Nov 2026): discounts are included, and the administrator sets
the maximum percentage for each discount.

Three sources, at most one per booking (the larger one wins):
- PROMO_CODE rules: the guest (or staff) enters a code;
- AUTOMATIC rules: offers applied without a code (for example a long stay of 5+ nights);
- a staff MANUAL discount on a phone or walk-in booking, up to `manual_discount_max_percent` (configuration).
A discount reduces the stay charges (rooms and extra guests) before tax; food is not discounted. Every rule is
capped at its `max_percent` of the stay charges. The booking keeps the rule and the amount in its price snapshot;
a date or guest change re-applies the same rule (even if it has since ended) to the new stay.
"""
from __future__ import annotations

from datetime import date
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


def _why_not(db: Session, rule, check_in: date, nights: int) -> str | None:
    if not rule.is_active:
        return "is not active"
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
           errors: list[str]) -> dict | None:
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
            why = "does not exist" if r is None else _why_not(db, r, check_in, nights)
            if why:
                errors.append(f"Promo code {promo_code.strip().upper()} {why}")
            else:
                options.append({"source": "PROMO_CODE", "rule_id": r.id, "code": r.code, "name": r.rule_name,
                                "amount": amount_for(r, stay_value)})
        for r in db.execute(text("SELECT * FROM resort_app.discount_rules WHERE resort_id = :r AND kind = 'AUTOMATIC' "
                                 "AND is_active"), {"r": resort_id}):
            if _why_not(db, r, check_in, nights) is None:
                options.append({"source": "AUTOMATIC", "rule_id": r.id, "code": None, "name": r.rule_name,
                                "amount": amount_for(r, stay_value)})
    if manual_percent:
        cap = cfg.manual_discount_max_percent
        if cap is None:
            errors.append("Manual discounts are switched off (administrator setting)")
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
        return self


def list_rules(db: Session, resort: Resort) -> list[dict]:
    return [dict(r._mapping) for r in db.execute(text("""
        SELECT d.*, (SELECT count(*) FROM resort_app.bookings b WHERE b.discount_rule_id = d.id
                      AND b.status::text = ANY(:s)) AS uses,
               (SELECT COALESCE(sum(b.discount_amount), 0) FROM resort_app.bookings b WHERE b.discount_rule_id = d.id
                      AND b.status::text = ANY(:s)) AS given
          FROM resort_app.discount_rules d WHERE d.resort_id = :r ORDER BY d.is_active DESC, d.id"""),
        {"r": resort.id, "s": list(ACTIVE_BOOKING)})]


def save_rule(db: Session, resort: Resort, body: DiscountIn, actor: int, rid: int | None = None) -> dict:
    vals = {**body.model_dump(), "code": body.code.upper() if body.code else None, "r": resort.id, "u": actor, "id": rid}
    dup = _rule(db, "resort_id = :r AND upper(code) = upper(:c) AND (CAST(:id AS bigint) IS NULL OR id <> :id)",
                {"r": resort.id, "c": vals["code"], "id": rid}) if vals["code"] else None
    if dup:
        raise HTTPException(409, f"Promo code {vals['code']} already exists")
    before = None
    if rid is None:
        rid = db.execute(text(
            "INSERT INTO resort_app.discount_rules (resort_id, rule_name, kind, code, discount_type, value, max_percent, "
            "min_nights, valid_from, valid_to, max_uses, is_active, created_by_user_id) VALUES (:r, :rule_name, :kind, "
            ":code, :discount_type, :value, :max_percent, :min_nights, :valid_from, :valid_to, :max_uses, :is_active, :u) "
            "RETURNING id"), vals).scalar()
    else:
        old = _rule(db, "id = :id AND resort_id = :r", vals)
        if old is None:
            raise HTTPException(404, "Discount not found")
        before = {k: str(v) for k, v in old._mapping.items() if k in body.model_fields}
        db.execute(text(
            "UPDATE resort_app.discount_rules SET rule_name = :rule_name, kind = :kind, code = :code, "
            "discount_type = :discount_type, value = :value, max_percent = :max_percent, min_nights = :min_nights, "
            "valid_from = :valid_from, valid_to = :valid_to, max_uses = :max_uses, is_active = :is_active, "
            "updated_at = now() WHERE id = :id"), vals)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="discount_rules", entity_id=rid,
                action="CREATE" if before is None else "UPDATE", before=before,
                after={k: str(v) for k, v in body.model_dump().items()})
    return next(x for x in list_rules(db, resort) if x["id"] == rid)
