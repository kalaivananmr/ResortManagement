"""Endpoints available to any signed-in user (guest or employee)."""
from datetime import date

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user, get_resort, require_permission
from app.db import get_db
from app.services import occupancy, terms_service

router = APIRouter(prefix="/api", tags=["common"])


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user)):
    from app import menus
    allowed = [m for m in menus.MENUS if m.code in user.menus]
    return {"user_id": user.user_id, "username": user.username, "display_name": user.display_name,
            "email": user.email, "roles": sorted(user.roles), "permissions": sorted(user.permissions),
            "is_employee": user.is_employee, "local_sign_in": user.local,
            # CR-2: the sidebar is built from these (registry order); pages of other menus are refused.
            "menus": [m.out() for m in allowed],
            "denied_paths": [m.path for m in menus.MENUS if m.code not in user.menus]}


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


@router.post("/auth/login")
def staff_login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    """12 Dec 2026: staff other than administrators sign in here with their user name and password (default
    'muttram@1' until they change it). Administrators use the Keycloak sign-in."""
    from fastapi import HTTPException
    from sqlalchemy import func, select

    from app.models import Role, User, UserRole
    from app.routers.booking import client_ip
    from app.services import local_auth
    from app.services.audit import write_audit
    name, ip = body.username.strip(), client_ip(request)
    local_auth.check_throttle(name, ip)
    resort = get_resort(db)
    u = db.scalar(select(User).where(User.resort_id == resort.id, func.lower(User.username) == name.lower()))
    if u is None or not local_auth.verify_password(body.password, u.password_hash):
        local_auth.note_failure(name, ip)
        raise HTTPException(401, "Wrong user name or password")
    if not u.is_active:
        raise HTTPException(403, "This account is switched off. Ask the administrator.")
    is_admin = db.scalar(select(func.count()).select_from(UserRole).join(Role, Role.id == UserRole.role_id)
                         .where(UserRole.user_id == u.id, Role.role_code == "ADMIN"))
    if is_admin:
        raise HTTPException(403, "Administrators sign in with the administrator sign-in (authenticator app)")
    local_auth.clear_failures(name)
    token, expires_in = local_auth.issue_token(u.id, u.username)
    write_audit(db, resort_id=resort.id, actor_user_id=u.id, entity_name="users", entity_id=u.id,
                action="SIGN_IN", before=None, after={"username": u.username, "ip": ip})
    return {"access_token": token, "token_type": "bearer", "expires_in": expires_in,
            "username": u.username, "display_name": u.display_name}


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/auth/change-password")
def change_password(body: PasswordChangeIn, db: Session = Depends(get_db),
                    user: CurrentUser = Depends(get_current_user)):
    from fastapi import HTTPException

    from app.models import User
    from app.services import local_auth
    from app.services.audit import write_audit
    if not user.local:
        raise HTTPException(409, "Administrators change their password in the administrator sign-in")
    u = db.get(User, user.user_id)
    if not local_auth.verify_password(body.current_password, u.password_hash):
        raise HTTPException(422, "The current password is wrong")
    if body.new_password == body.current_password:
        raise HTTPException(422, "Choose a password different from the current one")
    u.password_hash = local_auth.hash_password(body.new_password)
    write_audit(db, resort_id=user.resort_id, actor_user_id=user.user_id, entity_name="users", entity_id=u.id,
                action="PASSWORD_CHANGED", before=None, after={"username": u.username})
    return {"changed": True}


@router.get("/ping")
def ping(db: Session = Depends(get_db)):
    """No sign-in needed: used by the installation scripts and monitoring to see that the API and database answer.
    Detailed checks (backups, payments, WhatsApp) are on the administrator's System health page."""
    from sqlalchemy import text
    from app.config import settings
    db.execute(text("SELECT 1"))
    return {"status": "ok", "version": "1.11.0",
            "mode": "pilot" if settings.payment_gateway == "simulator" else "live"}


@router.get("/branding")
def branding(db: Session = Depends(get_db)):
    """No sign-in needed: the login and guest pages show the colour, the property name and how to pay by UPI."""
    from app.services.pricing import active_rooms
    r = get_resort(db)
    rooms = active_rooms(db, r.id)
    from fastapi import HTTPException

    from app.services.config_service import effective_config
    corporate = None
    try:
        cfg = effective_config(db, r.id)
        separately = cfg.rooms_bookable_separately   # CR-6: room split by configuration
        if cfg.corporate_enabled:                    # CR-8: what the booking page shows for the corporate package
            corporate = {"rate_per_person": cfg.corporate_rate_per_person, "min_persons": cfg.corporate_min_persons,
                         "max_persons": cfg.corporate_max_persons, "start": cfg.corporate_check_in_time,
                         "end": cfg.corporate_check_out_time, "alcohol_policy": cfg.corporate_alcohol_policy}
    except HTTPException:           # no configuration in effect today
        separately = False
    return {"brand_color": r.brand_color, "property_name": r.name, "property_type": r.property_type,
            "rooms_bookable_separately": separately, "corporate": corporate,
            "whole_property_capacity": r.whole_property_capacity or sum(x.max_guests for x in rooms),
            "address": r.billing_address, "gstin": r.gstin, "upi_ids": r.upi_ids or []}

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
