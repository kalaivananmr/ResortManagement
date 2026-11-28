"""/api/admin/* : Administrator only (A2.1 'Configure any parameter: Administrator only')."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_permission
from app.db import get_db
from app.models import AuditLog, Permission, Role, RolePermission, User, UserRole
from app.services import config_service, terms_service
from app.services.audit import write_audit
from app.services.config_service import ConfigValues

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


# ---------- Resort and configuration ----------

class ResortUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    timezone: str = Field(min_length=1, max_length=64)


@router.get("/resort")
def get_resort_master(db: Session = Depends(get_db)):
    r = get_resort(db)
    return {"id": r.id, "name": r.name, "code": r.code, "timezone": r.timezone}


@router.put("/resort")
def update_resort(body: ResortUpdate, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("config.manage"))):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo(body.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Timezone must be an IANA identifier such as Asia/Kolkata")
    r = get_resort(db)
    before = {"name": r.name, "timezone": r.timezone}
    r.name, r.timezone = body.name, body.timezone
    write_audit(db, resort_id=r.id, actor_user_id=user.user_id, entity_name="resorts", entity_id=r.id,
                action="UPDATE", before=before, after=body.model_dump())
    return {"id": r.id, "name": r.name, "code": r.code, "timezone": r.timezone}


@router.get("/configuration")
def list_configuration(db: Session = Depends(get_db)):
    resort = get_resort(db)
    current = config_service.effective_config(db, resort.id)
    return {"current_id": current.id,
            "versions": [config_service.snapshot(c) for c in config_service.list_versions(db, resort.id)]}


@router.get("/configuration/{config_id}")
def get_configuration(config_id: int, db: Session = Depends(get_db)):
    resort = get_resort(db)
    for c in config_service.list_versions(db, resort.id):
        if c.id == config_id:
            return config_service.snapshot(c)
    raise HTTPException(404, "Configuration not found")


@router.put("/configuration/{config_id}")
def update_configuration(config_id: int, body: ConfigValues, db: Session = Depends(get_db),
                         user: CurrentUser = Depends(require_permission("config.manage"))):
    cfg = config_service.update_config(db, get_resort(db), config_id, body, user.user_id)
    return config_service.snapshot(cfg)


class NewVersion(BaseModel):
    effective_from: date
    effective_to: date | None = None
    close_previous: bool = True
    values: ConfigValues


@router.post("/configuration", status_code=201)
def create_configuration(body: NewVersion, db: Session = Depends(get_db),
                         user: CurrentUser = Depends(require_permission("config.manage"))):
    cfg = config_service.create_version(db, get_resort(db), body.values, body.effective_from,
                                        body.effective_to, body.close_previous, user.user_id)
    return config_service.snapshot(cfg)


# ---------- Terms, house rules, privacy notice ----------

def _terms_out(v) -> dict:
    return {"id": v.id, "document_type": v.document_type, "version_label": v.version_label,
            "effective_from": v.effective_from, "created_at": v.created_at, "content": v.content}


@router.get("/terms")
def list_terms(document_type: str | None = None, db: Session = Depends(get_db)):
    resort = get_resort(db)
    current = {}
    for t in terms_service.DOCUMENT_TYPES:
        try:
            current[t] = terms_service.current_version(db, resort.id, t).id
        except HTTPException:
            current[t] = None
    return {"current": current,
            "versions": [_terms_out(v) for v in terms_service.list_versions(db, resort.id, document_type)]}


class PreviewRequest(BaseModel):
    content: str
    on: date | None = None


@router.post("/terms/preview")
def preview_terms(body: PreviewRequest, db: Session = Depends(get_db)):
    return terms_service.render_for(db, get_resort(db), body.content, body.on)


class PublishRequest(BaseModel):
    document_type: str
    version_label: str = Field(min_length=1, max_length=30)
    content: str = Field(min_length=1)
    effective_from: datetime


@router.post("/terms", status_code=201)
def publish_terms(body: PublishRequest, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("terms.manage"))):
    v = terms_service.publish_version(db, get_resort(db), document_type=body.document_type.upper(),
                                      version_label=body.version_label, content=body.content,
                                      effective_from=body.effective_from, actor_id=user.user_id)
    return _terms_out(v)


# ---------- Users, roles, permissions ----------

@router.get("/access")
def access_matrix(db: Session = Depends(get_db)):
    resort = get_resort(db)
    roles = db.scalars(select(Role).where(Role.resort_id == resort.id).order_by(Role.id)).all()
    perms = db.scalars(select(Permission).order_by(Permission.id)).all()
    grants = db.execute(select(RolePermission.role_id, RolePermission.permission_id)).all()
    users = db.scalars(select(User).where(User.resort_id == resort.id).order_by(User.id)).all()
    user_roles = db.execute(select(UserRole.user_id, Role.role_code)
                            .join(Role, Role.id == UserRole.role_id)).all()
    return {
        "roles": [{"id": r.id, "code": r.role_code, "name": r.role_name} for r in roles],
        "permissions": [{"id": p.id, "code": p.permission_code, "description": p.description} for p in perms],
        "grants": [{"role_id": g[0], "permission_id": g[1]} for g in grants],
        "users": [{"id": u.id, "display_name": u.display_name, "email": u.email, "is_active": u.is_active,
                   "created_at": u.created_at,
                   "roles": sorted(rc for uid, rc in user_roles if uid == u.id)} for u in users],
        "identity_provider": "Keycloak realm 'lakshmi-resort' (staff MFA: TOTP required)",
    }


# ---------- Audit log ----------

@router.get("/audit-logs")
def audit_logs(entity_name: str | None = None, limit: int = Query(100, le=500), offset: int = 0,
               db: Session = Depends(get_db),
               _: CurrentUser = Depends(require_permission("audit.view"))):
    resort = get_resort(db)
    q = select(AuditLog, User.display_name).outerjoin(User, User.id == AuditLog.actor_user_id) \
        .where(AuditLog.resort_id == resort.id)
    cq = select(func.count()).select_from(AuditLog).where(AuditLog.resort_id == resort.id)
    if entity_name:
        q = q.where(AuditLog.entity_name == entity_name)
        cq = cq.where(AuditLog.entity_name == entity_name)
    rows = db.execute(q.order_by(AuditLog.id.desc()).limit(limit).offset(offset)).all()
    return {"total": db.scalar(cq), "items": [
        {"id": a.id, "created_at": a.created_at, "actor": name or "system", "entity_name": a.entity_name,
         "entity_id": a.entity_id, "action": a.action, "before": a.before_data, "after": a.after_data,
         "correlation_id": a.correlation_id} for a, name in rows]}


# ---------- SMS outbox (dummy sender until an SMS provider is configured) ----------

@router.get("/sms-outbox")
def sms_outbox(limit: int = Query(50, le=200), db: Session = Depends(get_db)):
    """Messages 'sent' by SMS. With the dummy provider nothing reaches a phone; codes are never stored."""
    from sqlalchemy import text as sa_text
    from app.config import settings
    resort = get_resort(db)
    rows = db.execute(sa_text(
        "SELECT id, event_code, status, provider_message_id, payload, sent_at FROM resort_app.notifications "
        "WHERE resort_id = :r AND channel = 'SMS' ORDER BY id DESC LIMIT :l"), {"r": resort.id, "l": limit})
    return {"provider": settings.sms_provider, "items": [dict(r._mapping) for r in rows]}
