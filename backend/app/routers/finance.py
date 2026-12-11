"""/api/finance: daily reconciliation (A6.7, B8.13, A16-28, A16-35) and the accounts (10 Dec 2026).
Accounts and Administrator."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_employee, require_permission
from app.db import get_db
from app.services import accounts, reconciliation
from app.services.config_service import resort_today

router = APIRouter(prefix="/api/finance", tags=["finance"], dependencies=[Depends(require_employee)])
# 11 Dec 2026: heads of expense and income, under Resort configuration (Administrator, or whoever has that menu).
admin = APIRouter(prefix="/api/admin/configuration/account-categories", tags=["admin: account categories"],
                  dependencies=[Depends(require_admin)])
Recon = Depends(require_permission("finance.reconcile"))


@router.get("/reconciliation")
def report(day: date | None = None, db: Session = Depends(get_db), _: CurrentUser = Recon):
    return reconciliation.report(db, day)


class RunIn(BaseModel):
    settlement_date: date | None = None   # default: yesterday (resort time)


@router.post("/reconciliation/run")
def run(body: RunIn, db: Session = Depends(get_db), user: CurrentUser = Recon):
    resort = get_resort(db)
    day = body.settlement_date or resort_today(db, resort.id) - timedelta(days=1)
    return reconciliation.run(db, resort, day, user.user_id)


class ResolveIn(BaseModel):
    notes: str = Field(min_length=3, max_length=500)
    write_off: bool = False


@router.post("/reconciliation/items/{item_id}/resolve")
def resolve(item_id: int, body: ResolveIn, db: Session = Depends(get_db), user: CurrentUser = Recon):
    i = reconciliation.resolve(db, get_resort(db), item_id, user.user_id, body.notes, body.write_off)
    return {"id": i.id, "status": i.status}


# ---------------------------------------------------------------- accounts (change request of 10 Dec 2026)

Acc = Depends(require_permission("accounts.manage"))


@router.get("/accounts/month")
def accounts_month(month: str = Query(pattern=r"^\d{4}-\d{2}$"), db: Session = Depends(get_db),
                   _: CurrentUser = Acc):
    """Income, expenses and net profit or loss for one month (India dates, cash basis)."""
    return accounts.month_report(db, get_resort(db), month)


@router.get("/accounts/year")
def accounts_year(fy: int | None = Query(default=None, ge=2000, le=2100), format: str = "json",
                  db: Session = Depends(get_db), _: CurrentUser = Acc):
    """Financial year summary, 1 April to 31 March (fy=2026 is FY 2026-27). format=csv for the accountant."""
    resort = get_resort(db)
    rep = accounts.year_report(db, resort, fy if fy is not None else accounts.fy_of(accounts.today(resort)))
    if format == "csv":
        return Response(accounts.year_csv(rep), media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="profit_and_loss_FY{rep["financial_year"]}.csv"'})
    return rep


@router.post("/accounts/expenses", status_code=201)
def add_expense(body: accounts.ExpenseIn, db: Session = Depends(get_db), user: CurrentUser = Acc):
    return accounts.add_expense(db, get_resort(db), body, user.user_id)


@router.post("/accounts/expenses/{eid}/void")
def void_expense(eid: int, body: accounts.VoidIn, db: Session = Depends(get_db), user: CurrentUser = Acc):
    """A mistake is voided with a reason (and entered again); expenses are never edited or deleted."""
    return accounts.void_expense(db, get_resort(db), eid, body.reason, user.user_id)


@router.post("/accounts/incomes", status_code=201)
def add_income(body: accounts.IncomeIn, db: Session = Depends(get_db), user: CurrentUser = Acc):
    """Other income (not from guests' bookings): entered under the income heads; counts in the profit."""
    return accounts.add_income(db, get_resort(db), body, user.user_id)


@router.post("/accounts/incomes/{iid}/void")
def void_income(iid: int, body: accounts.VoidIn, db: Session = Depends(get_db), user: CurrentUser = Acc):
    return accounts.void_income(db, get_resort(db), iid, body.reason, user.user_id)


Cfg = Depends(require_permission("config.manage"))


@admin.get("")
def list_heads(db: Session = Depends(get_db), _: CurrentUser = Cfg):
    """Both lists with the removed heads (kept for their entries) and how many entries use each."""
    resort = get_resort(db)
    return {k.lower(): accounts.categories(db, resort, k, active_only=False) for k in accounts.KINDS}


@admin.post("", status_code=201)
def add_head(body: accounts.CategoryIn, db: Session = Depends(get_db), user: CurrentUser = Cfg):
    return accounts.add_category(db, get_resort(db), body, user.user_id)


@admin.delete("/{cid}")
def delete_head(cid: int, db: Session = Depends(get_db), user: CurrentUser = Cfg):
    """An unused head is deleted; one with entries is removed from the lists and kept for those entries."""
    return accounts.delete_category(db, get_resort(db), cid, user.user_id)
