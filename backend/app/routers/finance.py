"""/api/finance: daily reconciliation (A6.7, B8.13, A16-28, A16-35). Accounts and Administrator."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_employee, require_permission
from app.db import get_db
from app.services import reconciliation
from app.services.config_service import resort_today

router = APIRouter(prefix="/api/finance", tags=["finance"], dependencies=[Depends(require_employee)])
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
