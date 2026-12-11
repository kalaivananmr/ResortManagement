"""Simple accounts (change request of 10 Dec 2026; design: docs/designs/accounts.md).

Income is worked out from the money guests paid (cash basis: the India date the money was received), never typed
in. Expenses are entered under a few fixed heads; a mistake is voided and entered again. Net profit or loss per
month, and a summary for the Indian financial year (1 April - 31 March) for income tax.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.services.audit import write_audit

# Heads of expense. ASSET (an AC, furniture, a pump...) is listed separately and not taken off profit: the
# accountant handles depreciation.
CATEGORIES = {"EB": "Electricity (EB)", "MAINTENANCE": "Maintenance", "FOOD": "Food", "GROCERY": "Grocery",
              "SALARY": "Salary", "BANK_CHARGES": "Bank & gateway charges", "OTHER": "Other expenses"}
ASSET = "ASSET"
COUNTED = ("SUCCESS", "PARTIALLY_REFUNDED", "REFUNDED", "DISPUTED")   # same as the booking's paid amount
CASH_LIMIT = Decimal("10000")   # section 40A(3): cash paid to one payee in one day above this is not allowed
ZERO = Decimal(0)
INCOME_KEYS = ("received_cash", "received_digital", "received", "refunds", "gst", "deposit_deductions", "turnover")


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
         WHERE b.resort_id = :r AND (p.status::text = 'NEEDS_REVIEW' OR (p.is_offline AND p.status::text = 'PENDING'))
           AND {_local('p.created_at')} >= :s AND {_local('p.created_at')} < :e"""),
        {"r": resort.id, "tz": resort.timezone, "s": start, "e": end}).one()
    return {"count": r[0], "amount": money(r[1])}


# ---------------------------------------------------------------- expenses (entered)

class ExpenseIn(BaseModel):
    expense_date: date
    category: str = Field(pattern="^(EB|MAINTENANCE|FOOD|GROCERY|SALARY|BANK_CHARGES|OTHER|ASSET)$")
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    paid_to: str | None = Field(default=None, max_length=120)
    payment_mode: str = Field(pattern="^(CASH|UPI|BANK|CARD|CHEQUE)$")
    bill_reference: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _tidy(self):
        for f in ("paid_to", "bill_reference", "note"):
            v = getattr(self, f)
            setattr(self, f, (v.strip() or None) if isinstance(v, str) else v)
        if self.category in ("OTHER", "ASSET") and not self.note:
            raise ValueError("Say what it was in the note (needed for Other expenses and Asset purchase)")
        return self


class VoidIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


COLS = ("e.id, e.expense_date, e.category, e.amount, e.paid_to, e.payment_mode, e.bill_reference, e.note, "
        "e.created_at, e.voided_at, e.void_reason, u.display_name AS entered_by")
FROM = "FROM resort_app.expenses e LEFT JOIN resort_app.users u ON u.id = e.created_by_user_id"


def label(category: str) -> str:
    return "Asset purchase" if category == ASSET else CATEGORIES[category]


def _row(r) -> dict:
    d = dict(r._mapping)
    d["category_label"] = label(d["category"])
    return d


def get_expense(db: Session, resort: Resort, eid: int) -> dict:
    r = db.execute(text(f"SELECT {COLS} {FROM} WHERE e.id = :i AND e.resort_id = :r"),
                   {"i": eid, "r": resort.id}).first()
    if r is None:
        raise HTTPException(404, "Expense not found")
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


def add_expense(db: Session, resort: Resort, body: ExpenseIn, actor: int) -> dict:
    if body.expense_date > today(resort):
        raise HTTPException(422, "An expense cannot be dated in the future")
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


def void_expense(db: Session, resort: Resort, eid: int, reason: str, actor: int) -> dict:
    before = get_expense(db, resort, eid)
    if before["voided_at"]:
        raise HTTPException(409, "This expense is already voided")
    db.execute(text("UPDATE resort_app.expenses SET voided_at = now(), voided_by_user_id = :u, void_reason = :x "
                    "WHERE id = :i"), {"i": eid, "u": actor, "x": reason})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="expenses", entity_id=eid,
                action="VOID", before={"amount": str(before["amount"]), "category": before["category"],
                                       "expense_date": str(before["expense_date"])}, after={"reason": reason})
    return get_expense(db, resort, eid)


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
        f"SELECT p.id, b.booking_reference AS reference, c.full_name AS guest, p.method, p.amount, p.status, "
        f"p.offline_reference AS transaction_ref, p.created_at FROM resort_app.payments p "
        f"JOIN resort_app.bookings b ON b.id = p.booking_id LEFT JOIN resort_app.customers c ON c.id = b.customer_id "
        f"WHERE b.resort_id = :r AND p.is_offline AND p.recorded_by_user_id = :u "
        f"AND {_local('p.created_at')} >= :s AND {_local('p.created_at')} < :e ORDER BY p.created_at DESC"),
        {"r": resort.id, "u": user_id, "s": start, "e": end, "tz": tz}).all()]
    live = [e for e in expenses if e["voided_at"] is None]
    counted = [p for p in received if p["status"] != "FAILED"]
    return {"month": month, "today": today(resort), "categories": {**CATEGORIES, ASSET: label(ASSET)},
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


def expenses_by_month(db: Session, resort: Resort, start: date, end: date) -> dict[str, dict[str, Decimal]]:
    rows = db.execute(text(
        "SELECT to_char(expense_date, 'YYYY-MM'), category, sum(amount) FROM resort_app.expenses "
        "WHERE resort_id = :r AND voided_at IS NULL AND expense_date >= :s AND expense_date < :e GROUP BY 1, 2"),
        {"r": resort.id, "s": start, "e": end}).all()
    out: dict[str, dict[str, Decimal]] = {}
    for month, cat, amount in rows:
        out.setdefault(month, {})[cat] = money(amount)
    return out


# ---------------------------------------------------------------- reports

def _summary(income: dict, spent: dict[str, Decimal]) -> dict:
    by_head = {c: spent.get(c, ZERO) for c in CATEGORIES}
    total = sum(by_head.values(), ZERO)
    return {"income": income, "expenses": by_head, "total_expenses": total,
            "profit": income["turnover"] - total, "assets": spent.get(ASSET, ZERO)}


def month_report(db: Session, resort: Resort, month: str) -> dict:
    start, end = month_bounds(month)
    key = f"{start:%Y-%m}"
    income = income_by_month(db, resort, start, end).get(key, _empty_income())
    spent = expenses_by_month(db, resort, start, end).get(key, {})
    rows = [_row(r) for r in db.execute(text(
        f"SELECT {COLS} {FROM} WHERE e.resort_id = :r AND e.expense_date >= :s AND e.expense_date < :e "
        "ORDER BY e.expense_date, e.id"), {"r": resort.id, "s": start, "e": end}).all()]
    # Section 40A(3): flag cash paid to one payee on one day above ₹10,000.
    day_cash: dict[tuple, Decimal] = {}
    for e in rows:
        if e["payment_mode"] == "CASH" and e["paid_to"] and not e["voided_at"]:
            k = (e["expense_date"], e["paid_to"].lower())
            day_cash[k] = day_cash.get(k, ZERO) + e["amount"]
    for e in rows:
        e["cash_limit_exceeded"] = bool(e["payment_mode"] == "CASH" and e["paid_to"] and not e["voided_at"]
                                        and day_cash[(e["expense_date"], e["paid_to"].lower())] > CASH_LIMIT)
    return {"month": key, "financial_year": fy_label(fy_of(start)), "categories": CATEGORIES,
            **_summary(income, spent), "not_counted": not_counted(db, resort, start, end), "entries": rows}


def year_report(db: Session, resort: Resort, fy: int) -> dict:
    start, end = date(fy, 4, 1), date(fy + 1, 4, 1)
    income = income_by_month(db, resort, start, end)
    spent = expenses_by_month(db, resort, start, end)
    months = []
    for i in range(12):
        y, m = (fy, 4 + i) if i < 9 else (fy + 1, i - 8)
        key = f"{y}-{m:02d}"
        months.append({"month": key, **_summary(income.get(key, _empty_income()), spent.get(key, {}))})
    total_income = {k: sum((mo["income"][k] for mo in months), ZERO) for k in INCOME_KEYS}
    total_spent = {c: sum((mo["expenses"][c] for mo in months), ZERO) for c in CATEGORIES}
    total_spent[ASSET] = sum((mo["assets"] for mo in months), ZERO)
    return {"financial_year": fy_label(fy), "fy": fy, "start": start, "end": date(fy + 1, 3, 31),
            "categories": CATEGORIES, "months": months, "total": _summary(total_income, total_spent)}


INCOME_COLS = {"received_cash": "Received in cash", "received_digital": "Received digitally (UPI, card, bank)",
               "refunds": "Refunds paid", "gst": "GST collected (estimated)",
               "deposit_deductions": "Deposit deductions kept", "turnover": "Turnover (excl. GST)"}


def year_csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"Profit and loss, financial year {report['financial_year']} "
                f"({report['start']:%d %b %Y} to {report['end']:%d %b %Y}), cash basis"])
    w.writerow(["Month", *INCOME_COLS.values(), *report["categories"].values(), "Total expenses",
                "Net profit / loss", "Asset purchases (not in profit)"])
    for row in [*report["months"], {"month": "Total", **report["total"]}]:
        w.writerow([row["month"], *(row["income"][k] for k in INCOME_COLS), *row["expenses"].values(),
                    row["total_expenses"], row["profit"], row["assets"]])
    w.writerow([])
    w.writerow(["GST collected is estimated from each booking; file GST from the GST summary report "
                "(invoices and credit notes). Expense amounts include any GST paid."])
    return buf.getvalue()
