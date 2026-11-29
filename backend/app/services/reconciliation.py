"""Daily payment reconciliation (A6.7, B8.13, A16-28, A16-35, DB-035, DB-046, DB-047).

Compares the system's payments and refunds with the gateway's records for one settlement day:
1. Gateway payment captured, missing or not SUCCESS in the system -> recorded through the normal
   confirmation path (source RECONCILIATION), including the late-payment rule (item 12).
2. Gateway payment that matches nothing in the system -> MISSING_IN_SYSTEM item for Accounts.
3. System SUCCESS online payment unknown to the gateway -> MISSING_AT_PROVIDER item.
4. Amount differences -> AMOUNT_MISMATCH item (set by the confirmation path).
5. Gateway refund processed but pending in the system -> SUCCESS.
6. A run summary is stored. Every fix is keyed on provider ids, so rerunning a day changes nothing.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_payments import Payment, ReconItem, Refund
from app.services import gateway as gw
from app.services import payments
from app.services.audit import write_audit


def run(db: Session, resort: Resort, day: date, actor: int | None) -> dict:
    tz = ZoneInfo(resort.timezone)
    start = datetime.combine(day, time(0), tz)
    end = start + timedelta(days=1)
    run_id = db.execute(text("INSERT INTO resort_app.reconciliation_runs (resort_id, settlement_date, "
                             "triggered_by_user_id) VALUES (:r, :d, :u) RETURNING id"),
                        {"r": resort.id, "d": day, "u": actor}).scalar()
    g = gw.gateway()
    fixed, listed, checked = [], [], 0
    gw_ids = set()
    for p in g.payments_between(start, end):
        checked += 1
        gw_ids.add(p["id"])
        if p["status"] != "captured":
            continue
        raw = {"id": p["id"], "order_id": p["order_id"], "amount": gw.paise(p["amount"]), "status": p["status"],
               "method": {v: k for k, v in gw.METHODS.items()}.get(p["method"], "other"), "notes": p["notes"]}
        outcome = payments.apply_gateway_payment(db, resort, raw, "RECONCILIATION", actor=actor)
        if outcome == "unmatched":
            payments._recon(db, None, None, p["id"], "MISSING_IN_SYSTEM",
                            f"Gateway payment {gw.rupees(raw['amount'])} matches no booking", day=day)
            listed.append(p["id"])
        elif outcome not in ("duplicate",):
            fixed.append({"provider_payment_id": p["id"], "outcome": outcome})
    ours = db.scalars(select(Payment).where(Payment.is_offline.is_(False), Payment.status == "SUCCESS",
                                            Payment.verified_at >= start, Payment.verified_at < end)).all()
    for p in ours:
        if p.provider_payment_id not in gw_ids:
            payments._recon(db, p, None, p.provider_payment_id, "MISSING_AT_PROVIDER",
                            "Recorded as paid but not found in the gateway's records for the day", day=day)
            listed.append(p.provider_payment_id)
    for r in g.refunds_between(start, end):
        if r["status"] == "processed":
            ref = db.scalar(select(Refund).where(Refund.provider_refund_id == r["id"]))
            if ref and ref.status == "PROCESSING":
                payments.refund_update(db, resort, r["id"], "SUCCESS")
                fixed.append({"provider_refund_id": r["id"], "outcome": "refund confirmed"})
    open_count = db.execute(text("SELECT count(*) FROM resort_app.payment_reconciliation_items "
                                 "WHERE settlement_date = :d AND status = 'OPEN'"), {"d": day}).scalar()
    summary = {"gateway_payments_checked": checked, "fixed": fixed, "listed": listed}
    db.execute(text("UPDATE resort_app.reconciliation_runs SET finished_at = now(), fixed_count = :f, open_count = :o, "
                    "summary = CAST(:s AS jsonb) WHERE id = :i"),
               {"f": len(fixed), "o": open_count, "s": __import__("json").dumps(summary, default=str), "i": run_id})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="reconciliation", entity_id=run_id,
                action="RUN", before=None, after={"date": day, "fixed": len(fixed), "open": open_count})
    return {"run_id": run_id, "settlement_date": day, "fixed": fixed, "open_items": open_count, "checked": checked}


def report(db: Session, day: date | None) -> dict:
    q = select(ReconItem).order_by(ReconItem.id.desc())
    if day:
        q = q.where(ReconItem.settlement_date == day)
    items = db.scalars(q.limit(200)).all()
    runs = db.execute(text("SELECT id, settlement_date, fixed_count, open_count, summary, started_at, finished_at "
                           "FROM resort_app.reconciliation_runs ORDER BY id DESC LIMIT 20")).all()
    refs = {p.id: p for p in db.scalars(select(Payment).where(Payment.id.in_([i.payment_id for i in items if i.payment_id] or [-1])))}
    booking_refs = dict(db.execute(text("SELECT p.id, b.booking_reference FROM resort_app.payments p JOIN "
                                        "resort_app.bookings b ON b.id = p.booking_id WHERE p.id = ANY(:ids)"),
                                   {"ids": list(refs) or [-1]}).all())
    return {"items": [{"id": i.id, "date": i.settlement_date, "type": i.mismatch_type, "status": i.status,
                       "provider_reference": i.provider_reference, "payment_id": i.payment_id,
                       "booking": booking_refs.get(i.payment_id), "refund_id": i.refund_id,
                       "notes": i.resolution_notes, "created_at": i.created_at} for i in items],
            "runs": [dict(r._mapping) for r in runs]}


def resolve(db: Session, resort: Resort, item_id: int, actor: int, notes: str, write_off: bool) -> ReconItem:
    item = db.get(ReconItem, item_id)
    if item is None:
        raise HTTPException(404, "Item not found")
    if item.status != "OPEN":
        raise HTTPException(409, f"Item is already {item.status}")
    item.status = "WRITTEN_OFF" if write_off else "RESOLVED"
    item.resolved_by_user_id, item.resolution_notes = actor, f"{item.resolution_notes or ''} | {notes}"[:2000]
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="reconciliation_items", entity_id=item.id,
                action=item.status, before={"status": "OPEN"}, after={"status": item.status, "notes": notes})
    return item
