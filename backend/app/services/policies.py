"""Cancellation policies (A7.1, B6.7). Item 4 (decided): tiers are set by the administrator.

A new policy is a new version from a date; the previous one is closed the day before. Tiers must
cover every time before check-in with no gaps or overlaps: the first tier starts at 0 hours, each
tier starts where the previous one ends, and the last tier has no upper limit. 1 to 9 tiers.
Bookings keep the policy they were confirmed under (A7.4); a date change moves them to the policy
in force at that time (D-17h).
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.services.audit import write_audit


class TierIn(BaseModel):
    min_hours: Decimal = Field(ge=0)
    max_hours: Decimal | None = None
    refund_percentage: Decimal = Field(ge=0, le=100)


class PolicyIn(BaseModel):
    policy_name: str = Field(min_length=3, max_length=120)
    effective_from: date
    tiers: list[TierIn] = Field(min_length=1, max_length=9)

    @model_validator(mode="after")
    def _coverage(self):
        ts = sorted(self.tiers, key=lambda t: t.min_hours)
        if ts[0].min_hours != 0:
            raise ValueError("The first tier must start at 0 hours before check-in (no gap at the start)")
        for a, b in zip(ts, ts[1:]):
            if a.max_hours is None:
                raise ValueError("Only the last tier can have no upper limit")
            if a.max_hours != b.min_hours:
                raise ValueError(f"Tiers must join without gaps or overlaps: a tier ends at {a.max_hours} h "
                                 f"but the next starts at {b.min_hours} h")
        for t in ts:
            if t.max_hours is not None and t.max_hours <= t.min_hours:
                raise ValueError("Each tier must end after it starts")
        if ts[-1].max_hours is not None:
            raise ValueError("The last tier must have no upper limit (it covers bookings cancelled well in advance)")
        self.tiers = ts
        return self


def list_policies(db: Session, resort: Resort) -> list[dict]:
    pols = db.execute(text("SELECT id, policy_name, effective_from, effective_to, is_active, created_at "
                           "FROM resort_app.cancellation_policies WHERE resort_id = :r ORDER BY effective_from DESC, id DESC"),
                      {"r": resort.id}).all()
    out = []
    for p in pols:
        tiers = db.execute(text("SELECT tier_number, min_hours_before_checkin, max_hours_before_checkin, "
                                "refund_percentage FROM resort_app.cancellation_policy_tiers WHERE policy_id = :p "
                                "ORDER BY tier_number"), {"p": p.id}).all()
        out.append({**dict(p._mapping), "tiers": [{"tier": t[0], "min_hours": t[1], "max_hours": t[2],
                                                   "refund_percentage": t[3]} for t in tiers]})
    return out


def create_policy(db: Session, resort: Resort, body: PolicyIn, actor: int) -> dict:
    clash = db.execute(text("SELECT id FROM resort_app.cancellation_policies WHERE resort_id = :r AND is_active "
                            "AND effective_from >= :f"), {"r": resort.id, "f": body.effective_from}).first()
    if clash:
        raise HTTPException(409, "A policy already starts on or after that date")
    db.execute(text("UPDATE resort_app.cancellation_policies SET effective_to = :t WHERE resort_id = :r AND is_active "
                    "AND effective_from < :f AND (effective_to IS NULL OR effective_to >= :f)"),
               {"t": body.effective_from - timedelta(days=1), "r": resort.id, "f": body.effective_from})
    pid = db.execute(text("INSERT INTO resort_app.cancellation_policies (resort_id, policy_name, effective_from) "
                          "VALUES (:r, :n, :f) RETURNING id"),
                     {"r": resort.id, "n": body.policy_name, "f": body.effective_from}).scalar()
    for n, t in enumerate(body.tiers, start=1):
        db.execute(text("INSERT INTO resort_app.cancellation_policy_tiers (policy_id, tier_number, "
                        "min_hours_before_checkin, max_hours_before_checkin, refund_percentage, applies_to) "
                        "VALUES (:p, :n, :lo, :hi, :pct, 'BOTH')"),
                   {"p": pid, "n": n, "lo": t.min_hours, "hi": t.max_hours, "pct": t.refund_percentage})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="cancellation_policies", entity_id=pid,
                action="CREATE", before=None, after=body.model_dump())
    return next(p for p in list_policies(db, resort) if p["id"] == pid)
