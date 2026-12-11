"""Change request of 10 Dec 2026: the owner and front desk Android apps.

* /api/staff/expenses - the Expenses menu: day-to-day expenses entered at the resort, and the cash and UPI the user
  recorded at the desk. Only the user's own entries; no income or profit (that is the Accounts menu).
* /api/admin/access/mobile-apps - the administrator issues and switches off the apps' keys (User access
  configuration page; Administrator only).
"""
from datetime import date

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_employee, require_permission
from app.db import get_db
from app.services import accounts, app_keys

staff = APIRouter(prefix="/api/staff", tags=["staff: expenses"], dependencies=[Depends(require_employee)])
admin = APIRouter(prefix="/api/admin/access", tags=["admin: mobile apps"], dependencies=[Depends(require_admin)])
Enter = Depends(require_permission("expenses.enter"))
Users = Depends(require_permission("users.manage"))
APP = Path(pattern="^(OWNER|FRONT_DESK)$")


@staff.get("/expenses")
def my_entries(month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"), db: Session = Depends(get_db),
               user: CurrentUser = Enter):
    resort = get_resort(db)
    return accounts.desk_entries(db, resort, month or accounts.today(resort).strftime("%Y-%m"), user.user_id)


@staff.post("/expenses", status_code=201)
def add(body: accounts.ExpenseIn, db: Session = Depends(get_db), user: CurrentUser = Enter):
    return accounts.add_expense(db, get_resort(db), body, user.user_id)


@staff.post("/expenses/{eid}/void")
def void(eid: int, body: accounts.VoidIn, db: Session = Depends(get_db), user: CurrentUser = Enter):
    return accounts.void_own_expense(db, get_resort(db), eid, body.reason, user.user_id)


@admin.get("/mobile-apps")
def apps(db: Session = Depends(get_db), _: CurrentUser = Users):
    return app_keys.status_list(db, get_resort(db))


@admin.post("/mobile-apps/{app}/issue", status_code=201)
def issue(app: str = APP, db: Session = Depends(get_db), user: CurrentUser = Users):
    """A new key (shown once): build the app with it. The app's previous key stops working at once."""
    return app_keys.issue(db, get_resort(db), app, user.user_id)


@admin.post("/mobile-apps/{app}/revoke")
def revoke(app: str = APP, db: Session = Depends(get_db), user: CurrentUser = Users):
    return app_keys.revoke(db, get_resort(db), app, user.user_id)
