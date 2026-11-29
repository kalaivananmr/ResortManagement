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
    # D-27 (decided): GST details on the tax invoice are administrator settings.
    legal_name: str | None = Field(default=None, max_length=200)
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
    billing_address: str | None = Field(default=None, max_length=500)
    state_name: str | None = Field(default=None, max_length=60)
    invoice_prefix: str = Field(default="LR", pattern=r"^[A-Z0-9]{1,4}$")


RESORT_FIELDS = ["name", "timezone", "legal_name", "gstin", "billing_address", "state_name", "invoice_prefix"]


def _resort_out(r) -> dict:
    return {"id": r.id, "code": r.code, **{f: getattr(r, f) for f in RESORT_FIELDS}}


@router.get("/resort")
def get_resort_master(db: Session = Depends(get_db)):
    return _resort_out(get_resort(db))


@router.put("/resort")
def update_resort(body: ResortUpdate, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("config.manage"))):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo(body.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Timezone must be an IANA identifier such as Asia/Kolkata")
    r = get_resort(db)
    before = {f: getattr(r, f) for f in RESORT_FIELDS}
    for f in RESORT_FIELDS:
        setattr(r, f, getattr(body, f))
    from app.services.audit import changed_only
    b, a = changed_only(before, {f: getattr(r, f) for f in RESORT_FIELDS})
    if a:
        write_audit(db, resort_id=r.id, actor_user_id=user.user_id, entity_name="resorts", entity_id=r.id,
                    action="UPDATE", before=b, after=a)
    return _resort_out(r)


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
def sms_outbox(limit: int = Query(50, le=200), channel: str = "SMS", db: Session = Depends(get_db)):
    """Messages sent by SMS (or WHATSAPP / EMAIL / ALL). With dummy providers nothing leaves the server;
    OTP codes are never stored."""
    from sqlalchemy import text as sa_text
    from app.config import settings
    resort = get_resort(db)
    rows = db.execute(sa_text(
        "SELECT id, event_code, channel, status, provider_message_id, payload, sent_at, last_error, created_at "
        "FROM resort_app.notifications "
        "WHERE resort_id = :r AND (:c = 'ALL' OR channel = :c) ORDER BY id DESC LIMIT :l"),
        {"r": resort.id, "l": limit, "c": channel.upper()})
    return {"provider": settings.sms_provider, "whatsapp_provider": settings.whatsapp_provider,
            "email_provider": settings.email_provider, "items": [dict(r._mapping) for r in rows]}



# ---------- Refund approvals (D-29: every refund needs Administrator approval) ----------

@router.get("/refunds")
def list_refunds(status: str | None = "PENDING", db: Session = Depends(get_db)):
    from sqlalchemy import text as sa_text
    rows = db.execute(sa_text(
        "SELECT r.id, r.amount, r.status, r.refund_type, r.reason, r.created_at, r.initiated_by_user_id, "
        "u.display_name AS requested_by, b.booking_reference, p.amount AS payment_amount, p.method::text AS method "
        "FROM resort_app.refunds r JOIN resort_app.payments p ON p.id = r.payment_id "
        "JOIN resort_app.bookings b ON b.id = p.booking_id LEFT JOIN resort_app.users u ON u.id = r.initiated_by_user_id "
        "WHERE (CAST(:s AS text) IS NULL OR r.status = :s) ORDER BY r.id DESC LIMIT 200"), {"s": status})
    return [dict(x._mapping) for x in rows]


class RefundDecision(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=300)


@router.post("/refunds/{refund_id}/decide")
def decide_refund(refund_id: int, body: RefundDecision, db: Session = Depends(get_db),
                  user: CurrentUser = Depends(require_permission("refund.approve"))):
    from app.models_payments import Refund
    from app.services import payments
    r = db.get(Refund, refund_id)
    if r is None:
        raise HTTPException(404, "Refund not found")
    r = payments.decide_refund(db, get_resort(db), r, user.user_id, body.approve, body.note)
    return {"id": r.id, "status": r.status}
