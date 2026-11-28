"""Endpoints available to any signed-in user (guest or employee)."""
from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user, get_resort, require_permission
from app.db import get_db
from app.services import occupancy, terms_service

router = APIRouter(prefix="/api", tags=["common"])


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user)):
    return {"user_id": user.user_id, "username": user.username, "display_name": user.display_name,
            "email": user.email, "roles": sorted(user.roles), "permissions": sorted(user.permissions),
            "is_employee": user.is_employee}


@router.get("/terms/current/{document_type}")
def current_terms(document_type: str, db: Session = Depends(get_db),
                  _: CurrentUser = Depends(get_current_user)):
    """The document as the guest sees it, placeholders filled. Refused if any value is missing."""
    resort = get_resort(db)
    v = terms_service.current_version(db, resort.id, document_type.upper())
    result = terms_service.render_for(db, resort, v.content)
    if not result["publishable"]:
        from fastapi import HTTPException
        raise HTTPException(409, {"message": "This document cannot be shown until every placeholder has a value",
                                  "missing": result["missing"], "unknown": result["unknown"]})
    return {"id": v.id, "document_type": v.document_type, "version_label": v.version_label,
            "effective_from": v.effective_from, "rendered": result["rendered"]}


class OccupancyRequest(BaseModel):
    guest_ages: list[int] = Field(min_length=0, max_length=100)
    stay_date: date | None = None


@router.post("/occupancy/check")
def occupancy_check(body: OccupancyRequest, db: Session = Depends(get_db),
                    _: CurrentUser = Depends(require_permission("occupancy.check"))):
    for a in body.guest_ages:
        if a < 0 or a > 120:
            from fastapi import HTTPException
            raise HTTPException(422, "Guest age must be between 0 and 120")
    return occupancy.check_occupancy(db, get_resort(db).id, body.guest_ages, body.stay_date)
