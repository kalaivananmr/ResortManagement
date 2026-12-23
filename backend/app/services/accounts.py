"""Simple accounts (change request of 10 Dec 2026; design: docs/designs/accounts.md).

Income is worked out from the money guests paid (cash basis: the India date the money was received), never typed
in. Expenses are entered under heads; a mistake is voided and entered again. Net profit or loss per month, and a
summary for the Indian financial year (1 April - 31 March) for income tax.

11 Dec 2026: the heads of expense and of other income are set by the administrator (Resort configuration >
Account categories, table account_categories). Other income (hall rent, produce sold...) is entered like an
expense and counts in the profit with the guests' payments. A head that is removed keeps the entries made under it.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.services.audit import write_audit

COUNTED = ("SUCCESS", "PARTIALLY_REFUNDED", "REFUNDED", "DISPUTED")   # same as the booking's paid amount
CASH_LIMIT = Decimal("10000")   # section 40A(3): cash paid to one payee in one day above this is not allowed
ZERO = Decimal(0)
INCOME_KEYS = ("received_cash", "received_digital", "received", "refunds", "gst", "deposit_deductions", "turnover")
KINDS = ("EXPENSE", "INCOME")


def money(v) -> Decimal:
    return Decimal(v or 0).quantize(Decimal("0.01"), ROUND_HALF_UP)


def today(resort: Resort) -> date:
    return datetime.now(ZoneInfo(resort.timezone)).date()


def fy_of(d: date) -> int:
    """The financial year a date falls in, named by its first year: 2026 = 1 Apr 2026 - 31 Mar 2027."""
    return d.year if d.month >= 4 else d.year - 1


def fy_label(fy: int) -> str:
    return f"{fy}-{(fy + 1) % 100:02d}"


def month_bounds(month: str) -> tuple[date, date]:
    try:
        y, m = int(month[:4]), int(month[5:7])
        start = date(y, m, 1)
    except (ValueError, IndexError):
        raise HTTPException(422, "Month must be YYYY-MM")
    return start, date(y + (m == 12), m % 12 + 1, 1)


# ---------------------------------------------------------------- heads (account categories)

def categories(db: Session, resort: Resort, kind: str, *, active_only: bool = True) -> list[dict]:
    """The heads in order. With active_only=False also the removed ones, with how many entries use each."""
    table, = (("expenses",) if kind == "EXPENSE" else ("incomes",))
    rows = db.execute(text(
        f"SELECT c.id, c.kind, c.code, c.label, c.in_profit, c.needs_note, c.is_active, "
        f"(SELECT count(*) FROM resort_app.{table} x WHERE x.resort_id = c.resort_id AND x.category = c.code) AS used "
        f"FROM resort_app.account_categories c WHERE c.resort_id = :r AND c.kind = :k "
        f"{'AND c.is_active ' if active_only else ''}ORDER BY c.sort_order, c.label"),
        {"r": resort.id, "k": kind}).all()
    return [dict(r._mapping) for r in rows]


def _head(db: Session, resort: Resort, kind: str, code: str) -> dict:
    r = db.execute(text("SELECT code, label, in_profit, needs_note, is_active FROM resort_app.account_categories "
                        "WHERE resort_id = :r AND kind = :k AND code = :c"),
                   {"r": resort.id, "k": kind, "c": code}).first()
    if r is None or not r.is_active:
        what = "expense" if kind == "EXPENSE" else "income"
        raise HTTPException(422, f"Unknown {what} head {code}; choose one from the list (Resort configuration > "
                                 f"Account categories)")
    return dict(r._mapping)


def _heads(db: Session, resort: Resort, kind: str, used: set[str]) -> dict[str, dict]:
    """The heads a report shows: every active one, and a removed one when it has amounts in the period."""
    out = {}
    for c in categories(db, resort, kind, active_only=False):
        if c["is_active"] or c["code"] in used:
            out[c["code"]] = {"label": c["label"] + ("" if c["is_active"] else " (removed)"),
                              "in_profit": c["in_profit"]}
    for code in used - set(out):                 # should not happen; never lose an amount
        out[code] = {"label": code, "in_profit": True}
    return out


class CategoryIn(BaseModel):
    kind: str = Field(pattern="^(EXPENSE|INCOME)$")
    label: str = Field(min_length=2, max_length=60)
    in_profit: bool = True          # an expense head with False is shown apart (asset purchases)
    needs_note: bool = False


def _code(label: str) -> str:
    code = re.sub(r"[^A-Z0-9]+", "_", label.upper()).strip("_")[:20].strip("_")
    if not code:
        raise HTTPException(422, "The name needs letters or digits")
    return code


def add_category(db: Session, resort: Resort, body: CategoryIn, actor: int) -> dict:
    label = " ".join(body.label.split())
    in_profit = body.in_profit if body.kind == "EXPENSE" else True
    code = _code(label)
    if db.execute(text("SELECT 1 FROM resort_app.account_categories WHERE resort_id = :r AND kind = :k "
                       "AND is_active AND (code = :c OR lower(label) = lower(:l))"),
                  {"r": resort.id, "k": body.kind, "c": code, "l": label}).first():
        raise HTTPException(409, f"There is already a head called {label}")
    old = db.execute(text("SELECT id FROM resort_app.account_categories WHERE resort_id = :r AND kind = :k "
                          "AND code = :c"), {"r": resort.id, "k": body.kind, "c": code}).scalar()
    if old:      # a removed head of the same name comes back (its old entries are under it)
        db.execute(text("UPDATE resort_app.account_categories SET is_active = TRUE, label = :l, in_profit = :p, "
                        "needs_note = :n WHERE id = :i"),
                   {"i": old, "l": label, "p": in_profit, "n": body.needs_note})
        cid, action = old, "RESTORE"
    else:
        order = db.execute(text("SELECT COALESCE(max(sort_order), 0) + 1 FROM resort_app.account_categories "
                                "WHERE resort_id = :r AND kind = :k AND sort_order < 90"),
                           {"r": resort.id, "k": body.kind}).scalar()
        cid = db.execute(text(
            "INSERT INTO resort_app.account_categories (resort_id, kind, code, label, in_profit, needs_note, "
            "sort_order, created_by_user_id) VALUES (:r, :k, :c, :l, :p, :n, :o, :u) RETURNING id"),
            {"r": resort.id, "k": body.kind, "c": code, "l": label, "p": in_profit, "n": body.needs_note,
             "o": min(order, 89), "u": actor}).scalar()
        action = "CREATE"
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="account_categories", entity_id=cid,
                action=action, before=None, after={"kind": body.kind, "code": code, "label": label,
                                                   "in_profit": in_profit, "needs_note": body.needs_note})
    return next(c for c in categories(db, resort, body.kind, active_only=False) if c["id"] == cid)


def delete_category(db: Session, resort: Resort, cid: int, actor: int) -> dict:
    """Removed from the lists. A head with entries is kept for them (hidden); an unused one is deleted."""
    c = db.execute(text("SELECT kind, code, label, is_active FROM resort_app.account_categories "
                        "WHERE id = :i AND resort_id = :r"), {"i": cid, "r": resort.id}).first()
    if c is None or not c.is_active:
        raise HTTPException(404, "Head not found")
    if len(categories(db, resort, c.kind)) == 1:
        raise HTTPException(409, "Keep at least one head")
    used = next(x["used"] for x in categories(db, resort, c.kind) if x["id"] == cid)
    if used:
        db.execute(text("UPDATE resort_app.account_categories SET is_active = FALSE WHERE id = :i"), {"i": cid})
    else:
        db.execute(text("DELETE FROM resort_app.account_categories WHERE id = :i"), {"i": cid})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="account_categories", entity_id=cid,
                action="DELETE", before={"kind": c.kind, "code": c.code, "label": c.label},
                after={"kept_for_entries": used})
    return {"id": cid, "deleted": True, "kept_for_entries": used,
            "message": (f"{c.label} removed. Its {used} entr{'y' if used == 1 else 'ies'} keep it." if used
                        else f"{c.label} deleted.")}


# ---------------------------------------------------------------- income (computed from bookings)

def _local(col: str) -> str:
    """The India date of a timestamp column (database sessions run in UTC)."""
    return f"({col} AT TIME ZONE :tz)::date"


def income_by_month(db: Session, resort: Resort, start: date, end: date) -> dict[str, dict]:
    """Per month (YYYY-MM), start inclusive, end exclusive: received (cash / digital), refunds, the GST inside
    them (estimated with each booking's own tax / total ratio), deposit deductions kept, and turnover."""
    p = {"r": resort.id, "tz": resort.timezone, "s": start, "e": end, "st": list(COUNTED)}
    rows = db.execute(text(f"""
        WITH money AS (
          SELECT {_local('p.verified_at')} AS day,
                 CASE WHEN p.method::text = 'CASH' THEN p.amount ELSE 0 END AS cash,
                 CASE WHEN p.method::text = 'CASH' THEN 0 ELSE p.amount END AS digital, 0 AS refunded,
                 CASE WHEN b.total_amount > 0 THEN round(p.amount * COALESCE(b.tax_amount, 0) / b.total_amount, 2)
                      ELSE 0 END AS gst, 0 AS kept
            FROM resort_app.payments p JOIN resort_app.bookings b ON b.id = p.booking_id
           WHERE b.resort_id = :r AND p.status::text = ANY(:st) AND p.verified_at IS NOT NULL
          UNION ALL
          SELECT {_local('f.updated_at')}, 0, 0, f.amount,
                 CASE WHEN b.total_amount > 0 THEN -round(f.amount * COALESCE(b.tax_amount, 0) / b.total_amount, 2)
                      ELSE 0 END, 0
            FROM resort_app.refunds f JOIN resort_app.payments p ON p.id = f.payment_id
            JOIN resort_app.bookings b ON b.id = p.booking_id
           WHERE b.resort_id = :r AND f.status = 'SUCCESS'
          UNION ALL
          SELECT {_local('d.returned_at')}, 0, 0, 0, 0, d.deduction
            FROM resort_app.security_deposits d JOIN resort_app.bookings b ON b.id = d.booking_id
           WHERE b.resort_id = :r AND d.status = 'RETURNED' AND d.deduction > 0)
        SELECT to_char(day, 'YYYY-MM'), sum(cash), sum(digital), sum(refunded), sum(gst), sum(kept)
          FROM money WHERE day >= :s AND day < :e GROUP BY 1"""), p).all()
    out = {}
    for month, cash, digital, refunded, gst, kept in rows:
        i = {"received_cash": money(cash), "received_digital": money(digital), "refunds": money(refunded),
             "gst": money(gst), "deposit_deductions": money(kept)}
        i["received"] = i["received_cash"] + i["received_digital"]
        i["turnover"] = i["received"] - i["refunds"] - i["gst"] + i["deposit_deductions"]
        out[month] = i
    return out


def _empty_income() -> dict:
    return {k: ZERO for k in INCOME_KEYS}


def not_counted(db: Session, resort: Resort, start: date, end: date) -> dict:
    """Money that may have arrived but is not counted yet: waiting for review (gateway amount mismatch) or for a
    second person to verify an offline payment. Dated by when it was recorded."""
    r = db.execute(text(f"""
        SELECT count(*), COALESCE(sum(p.amount), 0) FROM resort_app.payments p
          JOIN resort_app.bookings b ON b.id = p.booking_id
         WHERE b.resort_id = :r AND (p.status::text = 'NEEDS_REVIEW' OR (p.is_offline AND p.status::text = 'PENDING')
                OR (p.is_offline AND p.status::text = 'SUCCESS' AND p.verified_at IS NULL))
           AND {_local('p.created_at')} >= :s AND {_local('p.created_at')} < :e"""),
        {"r": resort.id, "tz": resort.timezone, "s": start, "e": end}).one()
    return {"count": r[0], "amount": money(r[1])}


# ---------------------------------------------------------------- entries: expenses and other income

def _tidy(model, *fields):
    for f in fields:
        v = getattr(model, f)
        setattr(model, f, (v.strip() or None) if isinstance(v, str) else v)
    return model


class ExpenseIn(BaseModel):
    expense_date: date
    category: str = Field(pattern="^[A-Z0-9_]{1,20}$")
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    paid_to: str | None = Field(default=None, max_length=120)
    payment_mode: str = Field(pattern="^(CASH|UPI|BANK|CARD|CHEQUE)$")
    bill_reference: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _clean(self):
        return _tidy(self, "paid_to", "bill_reference", "note")


class IncomeIn(BaseModel):
    income_date: date
    category: str = Field(pattern="^[A-Z0-9_]{1,20}$")
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    received_from: str | None = Field(default=None, max_length=120)
    payment_mode: str = Field(pattern="^(CASH|UPI|BANK|CARD|CHEQUE)$")
    reference: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _clean(self):
        return _tidy(self, "received_from", "reference", "note")


class VoidIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


def _join(alias: str, kind: str) -> str:
    return (f"LEFT JOIN resort_app.account_categories c ON c.resort_id = {alias}.resort_id AND c.kind = '{kind}' "
            f"AND c.code = {alias}.category LEFT JOIN resort_app.users u ON u.id = {alias}.created_by_user_id")


COLS = ("e.id, e.expense_date, e.category, COALESCE(c.label, e.category) AS category_label, "
        "COALESCE(c.in_profit, TRUE) AS in_profit, e.amount, e.paid_to, e.payment_mode, e.bill_reference, e.note, "
        "e.created_at, e.voided_at, e.void_reason, u.display_name AS entered_by")
FROM = "FROM resort_app.expenses e " + _join("e", "EXPENSE")
ICOLS = ("i.id, i.income_date, i.category, COALESCE(c.label, i.category) AS category_label, i.amount, "
         "i.received_from, i.payment_mode, i.reference, i.note, i.created_at, i.voided_at, i.void_reason, "
         "u.display_name AS entered_by")
IFROM = "FROM resort_app.incomes i " + _join("i", "INCOME")


def _row(r) -> dict:
    return dict(r._mapping)


def get_expense(db: Session, resort: Resort, eid: int) -> dict:
    r = db.execute(text(f"SELECT {COLS} {FROM} WHERE e.id = :i AND e.resort_id = :r"),
                   {"i": eid, "r": resort.id}).first()
    if r is None:
        raise HTTPException(404, "Expense not found")
    return _row(r)


def get_income(db: Session, resort: Resort, iid: int) -> dict:
    r = db.execute(text(f"SELECT {ICOLS} {IFROM} WHERE i.id = :i AND i.resort_id = :r"),
                   {"i": iid, "r": resort.id}).first()
    if r is None:
        raise HTTPException(404, "Income entry not found")
    return _row(r)


def cash_over_limit(db: Session, resort: Resort, on: date, paid_to: str | None) -> Decimal | None:
    """Section 40A(3): the day's cash paid to this payee, when above ₹10,000."""
    if not paid_to:
        return None
    total = db.execute(text(
        "SELECT COALESCE(sum(amount), 0) FROM resort_app.expenses WHERE resort_id = :r AND voided_at IS NULL "
        "AND payment_mode = 'CASH' AND expense_date = :d AND lower(paid_to) = lower(:t)"),
        {"r": resort.id, "d": on, "t": paid_to}).scalar()
    return money(total) if total > CASH_LIMIT else None


def _check_entry(db: Session, resort: Resort, kind: str, on: date, category: str, note: str | None) -> dict:
    if on > today(resort):
        raise HTTPException(422, f"{'An expense' if kind == 'EXPENSE' else 'Income'} cannot be dated in the future")
    head = _head(db, resort, kind, category)
    if head["needs_note"] and not note:
        raise HTTPException(422, f"Say what it was in the note (needed for {head['label']})")
    return head


def add_expense(db: Session, resort: Resort, body: ExpenseIn, actor: int) -> dict:
    _check_entry(db, resort, "EXPENSE", body.expense_date, body.category, body.note)
    eid = db.execute(text(
        "INSERT INTO resort_app.expenses (resort_id, expense_date, category, amount, paid_to, payment_mode, "
        "bill_reference, note, created_by_user_id) VALUES (:r, :d, :c, :a, :t, :m, :b, :n, :u) RETURNING id"),
        {"r": resort.id, "d": body.expense_date, "c": body.category, "a": body.amount, "t": body.paid_to,
         "m": body.payment_mode, "b": body.bill_reference, "n": body.note, "u": actor}).scalar()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="expenses", entity_id=eid,
                action="CREATE", before=None, after=body.model_dump(mode="json"))
    out = get_expense(db, resort, eid)
    over = cash_over_limit(db, resort, body.expense_date, body.paid_to) if body.payment_mode == "CASH" else None
    out["warning"] = (f"Cash paid to {body.paid_to} on this day is now ₹{over:,.2f}. Cash payments above "
                      f"₹10,000 to one person in a day are not allowed as an expense for income tax "
                      f"(section 40A(3)); pay by bank or UPI.") if over else None
    return out


def add_income(db: Session, resort: Resort, body: IncomeIn, actor: int) -> dict:
    _check_entry(db, resort, "INCOME", body.income_date, body.category, body.note)
    iid = db.execute(text(
        "INSERT INTO resort_app.incomes (resort_id, income_date, category, amount, received_from, payment_mode, "
        "reference, note, created_by_user_id) VALUES (:r, :d, :c, :a, :f, :m, :x, :n, :u) RETURNING id"),
        {"r": resort.id, "d": body.income_date, "c": body.category, "a": body.amount, "f": body.received_from,
         "m": body.payment_mode, "x": body.reference, "n": body.note, "u": actor}).scalar()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="incomes", entity_id=iid,
                action="CREATE", before=None, after=body.model_dump(mode="json"))
    return get_income(db, resort, iid)


def _void(db: Session, resort: Resort, table: str, eid: int, reason: str, actor: int, before: dict) -> None:
    if before["voided_at"]:
        raise HTTPException(409, "This entry is already voided")
    db.execute(text(f"UPDATE resort_app.{table} SET voided_at = now(), voided_by_user_id = :u, void_reason = :x "
                    "WHERE id = :i"), {"i": eid, "u": actor, "x": reason})
    date_key = "expense_date" if table == "expenses" else "income_date"
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name=table, entity_id=eid, action="VOID",
                before={"amount": str(before["amount"]), "category": before["category"],
                        date_key: str(before[date_key])}, after={"reason": reason})


def void_expense(db: Session, resort: Resort, eid: int, reason: str, actor: int) -> dict:
    _void(db, resort, "expenses", eid, reason, actor, get_expense(db, resort, eid))
    return get_expense(db, resort, eid)


def void_income(db: Session, resort: Resort, iid: int, reason: str, actor: int) -> dict:
    _void(db, resort, "incomes", iid, reason, actor, get_income(db, resort, iid))
    return get_income(db, resort, iid)


# ---------------------------------------------------------------- the desk's own entries (10 Dec 2026)
# The Expenses page (front desk app) shows only what this user entered: their expenses and the cash and UPI they
# recorded at the desk. No income or profit.

def desk_entries(db: Session, resort: Resort, month: str, user_id: int) -> dict:
    start, end = month_bounds(month)
    rows = db.execute(text(f"SELECT {COLS} {FROM} WHERE e.resort_id = :r AND e.created_by_user_id = :u "
                           "AND e.expense_date >= :s AND e.expense_date < :e ORDER BY e.expense_date DESC, e.id DESC"),
                      {"r": resort.id, "u": user_id, "s": start, "e": end}).all()
    tz = resort.timezone
    expenses = []
    for r in rows:
        d = _row(r)
        d["can_void"] = d["voided_at"] is None and d["created_at"].astimezone(ZoneInfo(tz)).date() == today(resort)
        expenses.append(d)
    received = [dict(r._mapping) for r in db.execute(text(
        f"SELECT p.id, b.booking_reference AS reference, c.full_name AS guest, p.method, p.amount, "
        f"(CASE WHEN p.status::text = 'SUCCESS' AND p.verified_at IS NULL THEN 'PENDING' ELSE p.status::text END) AS status, "
        f"p.offline_reference AS transaction_ref, p.created_at FROM resort_app.payments p "
        f"JOIN resort_app.bookings b ON b.id = p.booking_id LEFT JOIN resort_app.customers c ON c.id = b.customer_id "
        f"WHERE b.resort_id = :r AND p.is_offline AND p.recorded_by_user_id = :u "
        f"AND {_local('p.created_at')} >= :s AND {_local('p.created_at')} < :e ORDER BY p.created_at DESC"),
        {"r": resort.id, "u": user_id, "s": start, "e": end, "tz": tz}).all()]
    live = [e for e in expenses if e["voided_at"] is None]
    counted = [p for p in received if p["status"] != "FAILED"]
    return {"month": month, "today": today(resort),
            "heads": [{k: c[k] for k in ("code", "label", "needs_note")} for c in categories(db, resort, "EXPENSE")],
            "expenses": expenses, "received": received,
            "totals": {"expenses": sum((money(e["amount"]) for e in live), ZERO),
                       "expenses_cash": sum((money(e["amount"]) for e in live if e["payment_mode"] == "CASH"), ZERO),
                       "received_cash": sum((money(p["amount"]) for p in counted if p["method"] == "CASH"), ZERO),
                       "received_upi": sum((money(p["amount"]) for p in counted if p["method"] == "UPI"), ZERO)}}


def void_own_expense(db: Session, resort: Resort, eid: int, reason: str, actor: int) -> dict:
    """The desk may void only its own entry, on the day it was entered; later corrections go to the accountant."""
    e = get_expense(db, resort, eid)
    owner = db.execute(text("SELECT created_by_user_id, created_at FROM resort_app.expenses WHERE id = :i"),
                       {"i": eid}).first()
    if owner.created_by_user_id != actor:
        raise HTTPException(403, "You can void only expenses you entered")
    if owner.created_at.astimezone(ZoneInfo(resort.timezone)).date() != today(resort):
        raise HTTPException(409, "An entry can be voided only on the day it was entered; ask the accountant")
    return void_expense(db, resort, e["id"], reason, actor)


def _by_month(db: Session, resort: Resort, table: str, date_col: str, start: date, end: date) -> dict[str, dict]:
    rows = db.execute(text(
        f"SELECT to_char({date_col}, 'YYYY-MM'), category, sum(amount) FROM resort_app.{table} "
        f"WHERE resort_id = :r AND voided_at IS NULL AND {date_col} >= :s AND {date_col} < :e GROUP BY 1, 2"),
        {"r": resort.id, "s": start, "e": end}).all()
    out: dict[str, dict[str, Decimal]] = {}
    for month, cat, amount in rows:
        out.setdefault(month, {})[cat] = money(amount)
    return out


def expenses_by_month(db: Session, resort: Resort, start: date, end: date) -> dict[str, dict[str, Decimal]]:
    return _by_month(db, resort, "expenses", "expense_date", start, end)


def other_income_by_month(db: Session, resort: Resort, start: date, end: date) -> dict[str, dict[str, Decimal]]:
    return _by_month(db, resort, "incomes", "income_date", start, end)


# ---------------------------------------------------------------- reports

def _summary(income: dict, spent: dict[str, Decimal], other: dict[str, Decimal], exp: dict, inc: dict) -> dict:
    """income: from the guests' payments; spent / other: amounts by head; exp / inc: the heads to show."""
    by_head = {c: spent.get(c, ZERO) for c, h in exp.items() if h["in_profit"]}
    capital = {c: spent.get(c, ZERO) for c, h in exp.items() if not h["in_profit"]}
    other_by = {c: other.get(c, ZERO) for c in inc}
    other_total = sum(other_by.values(), ZERO)
    total = sum(by_head.values(), ZERO)
    full = {**income, "other_income": other_total, "total_income": income["turnover"] + other_total}
    return {"income": full, "other_income": other_by, "expenses": by_head, "capital": capital,
            "total_expenses": total, "profit": full["total_income"] - total, "assets": sum(capital.values(), ZERO)}


def _labels(heads: dict, in_profit: bool | None = None) -> dict[str, str]:
    return {c: h["label"] for c, h in heads.items() if in_profit is None or h["in_profit"] == in_profit}


def _forms(db: Session, resort: Resort) -> dict:
    """The active heads for the entry forms."""
    pick = ("code", "label", "in_profit", "needs_note")
    return {"expense_heads": [{k: c[k] for k in pick} for c in categories(db, resort, "EXPENSE")],
            "income_heads": [{k: c[k] for k in pick} for c in categories(db, resort, "INCOME")]}


def month_report(db: Session, resort: Resort, month: str) -> dict:
    start, end = month_bounds(month)
    key = f"{start:%Y-%m}"
    income = income_by_month(db, resort, start, end).get(key, _empty_income())
    spent = expenses_by_month(db, resort, start, end).get(key, {})
    other = other_income_by_month(db, resort, start, end).get(key, {})
    exp, inc = _heads(db, resort, "EXPENSE", set(spent)), _heads(db, resort, "INCOME", set(other))
    rows = [_row(r) for r in db.execute(text(
        f"SELECT {COLS} {FROM} WHERE e.resort_id = :r AND e.expense_date >= :s AND e.expense_date < :e "
        "ORDER BY e.expense_date, e.id"), {"r": resort.id, "s": start, "e": end}).all()]
    incomes = [_row(r) for r in db.execute(text(
        f"SELECT {ICOLS} {IFROM} WHERE i.resort_id = :r AND i.income_date >= :s AND i.income_date < :e "
        "ORDER BY i.income_date, i.id"), {"r": resort.id, "s": start, "e": end}).all()]
    # Section 40A(3): flag cash paid to one payee on one day above ₹10,000.
    day_cash: dict[tuple, Decimal] = {}
    for e in rows:
        if e["payment_mode"] == "CASH" and e["paid_to"] and not e["voided_at"]:
            k = (e["expense_date"], e["paid_to"].lower())
            day_cash[k] = day_cash.get(k, ZERO) + e["amount"]
    for e in rows:
        e["cash_limit_exceeded"] = bool(e["payment_mode"] == "CASH" and e["paid_to"] and not e["voided_at"]
                                        and day_cash[(e["expense_date"], e["paid_to"].lower())] > CASH_LIMIT)
    return {"month": key, "financial_year": fy_label(fy_of(start)), "categories": _labels(exp, True),
            "capital_categories": _labels(exp, False), "income_categories": _labels(inc), **_forms(db, resort),
            **_summary(income, spent, other, exp, inc), "not_counted": not_counted(db, resort, start, end),
            "entries": rows, "incomes": incomes}


def year_report(db: Session, resort: Resort, fy: int) -> dict:
    start, end = date(fy, 4, 1), date(fy + 1, 4, 1)
    income = income_by_month(db, resort, start, end)
    spent = expenses_by_month(db, resort, start, end)
    other = other_income_by_month(db, resort, start, end)
    exp = _heads(db, resort, "EXPENSE", {c for m in spent.values() for c in m})
    inc = _heads(db, resort, "INCOME", {c for m in other.values() for c in m})
    months = []
    for i in range(12):
        y, m = (fy, 4 + i) if i < 9 else (fy + 1, i - 8)
        key = f"{y}-{m:02d}"
        months.append({"month": key, **_summary(income.get(key, _empty_income()), spent.get(key, {}),
                                                other.get(key, {}), exp, inc)})
    total_income = {k: sum((mo["income"][k] for mo in months), ZERO) for k in INCOME_KEYS}
    total_spent = {c: sum((spent.get(mo["month"], {}).get(c, ZERO) for mo in months), ZERO) for c in exp}
    total_other = {c: sum((mo["other_income"][c] for mo in months), ZERO) for c in inc}
    return {"financial_year": fy_label(fy), "fy": fy, "start": start, "end": date(fy + 1, 3, 31),
            "categories": _labels(exp, True), "capital_categories": _labels(exp, False),
            "income_categories": _labels(inc), "months": months,
            "total": _summary(total_income, total_spent, total_other, exp, inc)}


INCOME_COLS = {"received_cash": "Received in cash", "received_digital": "Received digitally (UPI, card, bank)",
               "refunds": "Refunds paid", "gst": "GST collected (estimated)",
               "deposit_deductions": "Deposit deductions kept", "turnover": "Turnover from guests (excl. GST)"}


def year_csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"Profit and loss, financial year {report['financial_year']} "
                f"({report['start']:%d %b %Y} to {report['end']:%d %b %Y}), cash basis"])
    inc, exp, cap = report["income_categories"], report["categories"], report["capital_categories"]
    w.writerow(["Month", *INCOME_COLS.values(), *inc.values(), "Total income", *exp.values(), "Total expenses",
                "Net profit / loss", *(f"{v} (not in profit)" for v in cap.values())])
    for row in [*report["months"], {"month": "Total", **report["total"]}]:
        w.writerow([row["month"], *(row["income"][k] for k in INCOME_COLS), *(row["other_income"][c] for c in inc),
                    row["income"]["total_income"], *(row["expenses"][c] for c in exp), row["total_expenses"],
                    row["profit"], *(row["capital"][c] for c in cap)])
    w.writerow([])
    w.writerow(["GST collected is estimated from each booking; file GST from the GST summary report "
                "(invoices and credit notes). Expense amounts include any GST paid."])
    return buf.getvalue()
