"""/api/admin/* : Administrator only (A2.1 'Configure any parameter: Administrator only')."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_permission
from app.db import get_db
from app.models import AuditLog, Permission, Role, RolePermission, User, UserRole
from app.services import config_service, keycloak_admin, local_auth, terms_service
from app.services.audit import write_audit
from app.services.config_service import ConfigValues

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


# ---------- Resort and configuration ----------

class UpiId(BaseModel):
    upi_id: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9._-]{2,256}@[A-Za-z][A-Za-z0-9.-]{1,63}$")
    label: str | None = Field(default=None, max_length=60)      # e.g. "Main account", "Manager's phone"


class ResortUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    timezone: str = Field(min_length=1, max_length=64)
    # D-27 (decided): GST details on the tax invoice are administrator settings.
    legal_name: str | None = Field(default=None, max_length=200)
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
    billing_address: str | None = Field(default=None, max_length=500)
    state_name: str | None = Field(default=None, max_length=60)
    invoice_prefix: str = Field(default="LR", pattern=r"^[A-Z0-9]{1,4}$")
    # CR-3: up to 9 UPI IDs for guests paying at the resort. Left out = unchanged.
    upi_ids: list[UpiId] | None = Field(default=None, max_length=9)
    property_type: str | None = Field(default=None, min_length=1, max_length=40)    # CR-1; left out = unchanged
    # 12 Dec 2026: the resort's WhatsApp number asked "payment received? Yes / No". Left out = unchanged; "" = none.
    payment_check_mobile: str | None = Field(default=None, max_length=20)


RESORT_FIELDS = ["name", "timezone", "legal_name", "gstin", "billing_address", "state_name", "invoice_prefix"]


def _resort_out(r) -> dict:
    return {"id": r.id, "code": r.code, **{f: getattr(r, f) for f in RESORT_FIELDS},
            "upi_ids": r.upi_ids or [], "property_type": r.property_type,
            "whole_property_capacity": r.whole_property_capacity, "payment_check_mobile": r.payment_check_mobile}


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
    fields = RESORT_FIELDS + [f for f in ("upi_ids", "property_type", "payment_check_mobile")
                              if getattr(body, f) is not None]
    before = {f: getattr(r, f) for f in fields}
    for f in RESORT_FIELDS:
        setattr(r, f, getattr(body, f))
    if body.upi_ids is not None:
        ids = [{"upi_id": u.upi_id.strip().lower(), "label": (u.label or "").strip() or None} for u in body.upi_ids]
        if len({u["upi_id"] for u in ids}) != len(ids):
            raise HTTPException(422, "Each UPI ID can be listed only once")
        r.upi_ids = ids
    if body.property_type is not None:
        r.property_type = body.property_type.strip()
    if body.payment_check_mobile is not None:
        from app.services.otp import normalise_mobile
        try:
            r.payment_check_mobile = normalise_mobile(body.payment_check_mobile) if body.payment_check_mobile.strip() \
                else None
        except Exception:   # noqa: BLE001
            raise HTTPException(422, "Enter the payment check WhatsApp number as a mobile number, e.g. +91 98450 12345")
    from app.services.audit import changed_only
    b, a = changed_only(before, {f: getattr(r, f) for f in fields})
    if a:
        write_audit(db, resort_id=r.id, actor_user_id=user.user_id, entity_name="resorts", entity_id=r.id,
                    action="UPDATE", before=b, after=a)
    return _resort_out(r)


class BrandingUpdate(BaseModel):
    brand_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


@router.put("/branding")
def update_branding(body: BrandingUpdate, db: Session = Depends(get_db),
                    user: CurrentUser = Depends(require_permission("config.manage"))):
    """The application's main colour; every page picks it up from /api/branding."""
    r = get_resort(db)
    new = body.brand_color.lower()
    if new != r.brand_color:
        write_audit(db, resort_id=r.id, actor_user_id=user.user_id, entity_name="resorts", entity_id=r.id,
                    action="UPDATE", before={"brand_color": r.brand_color}, after={"brand_color": new})
        r.brand_color = new
    return {"brand_color": r.brand_color}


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
        "identity_provider": "Administrators: Keycloak realm 'lakshmi-resort' (authenticator app required). "
                             "Other staff: user name and password of this application",
    }


# ---------- CR-2: user access configuration (menus per user) ----------

def _user_access(db: Session, resort, u: User) -> dict:
    from app import auth, menus
    from app.models import UserMenuAccess
    role_rows = db.execute(select(Role.id, Role.role_code).join(UserRole, UserRole.role_id == Role.id)
                           .where(UserRole.user_id == u.id)).all()
    roles = {c for _, c in role_rows}
    perms = set(db.scalars(select(Permission.permission_code)
                           .join(RolePermission, RolePermission.permission_id == Permission.id)
                           .where(RolePermission.role_id.in_([i for i, _ in role_rows] or [-1]))))
    overrides = dict(db.execute(select(UserMenuAccess.menu_code, UserMenuAccess.granted)
                                .where(UserMenuAccess.user_id == u.id)).all())
    eff = menus.effective(roles, perms, overrides)
    admin = "ADMIN" in roles
    return {"id": u.id, "display_name": u.display_name, "email": u.email, "is_active": u.is_active,
            "username": u.username, "local_sign_in": u.password_hash is not None,
            "roles": sorted(roles), "is_employee": bool(roles & auth.EMPLOYEE_ROLES),
            "menus": {m.code: {"default": m.default(roles, perms), "override": overrides.get(m.code),
                               "has": m.code in eff.menus,
                               "locked": (not m.grantable and not admin) or (not m.removable and admin)}
                      for m in menus.MENUS}}


@router.get("/user-access")
def user_access(db: Session = Depends(get_db), _: CurrentUser = Depends(require_permission("users.manage"))):
    """Every menu (from the menu registry, so menus added later appear here too) and, for each staff user, whether
    they have it by role, and the administrator's change if any."""
    from app import menus
    resort = get_resort(db)
    # The Android apps' own users are managed under Mobile apps, not here; deleted (switched off) users are hidden.
    users = db.scalars(select(User).where(User.resort_id == resort.id, User.is_active.is_(True),
                                          ~User.identity_provider_subject.startswith("app:")).order_by(User.id)).all()
    rows = [_user_access(db, resort, u) for u in users]
    return {"menus": [{**m.out(), "default_text": m.default_text, "grantable": m.grantable,
                       "removable": m.removable} for m in menus.MENUS],
            "users": [r for r in rows if r["is_employee"]],
            "guests_hidden": sum(not r["is_employee"] for r in rows),
            # 12 Dec 2026: staff are always added here with the default password; an administrator account needs
            # the Keycloak link (administrators keep the authenticator app).
            "can_create_staff": True, "staff_roles": _creatable_roles(),
            "default_password": local_auth.DEFAULT_PASSWORD}


def _creatable_roles() -> list[str]:
    return [r for r in keycloak_admin.STAFF_ROLES if r != "ADMIN" or keycloak_admin.configured()]


class StaffUserIn(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9._-]{3,40}$")
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(default="", max_length=60)
    email: str | None = Field(default=None, max_length=254, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: str


@router.post("/staff-users", status_code=201)
def create_staff_user(body: StaffUserIn, db: Session = Depends(get_db),
                      user: CurrentUser = Depends(require_permission("users.manage"))):
    """CR-11 (8 Dec 2026), changed 12 Dec 2026: the administrator adds a staff member here and the account appears
    in this list at once. Staff other than administrators get a sign-in of this service (no Keycloak) with the
    default password 'muttram@1'. An administrator account is still made in Keycloak with a temporary password and
    the authenticator app."""
    resort = get_resort(db)
    role = db.scalar(select(Role).where(Role.resort_id == resort.id, Role.role_code == body.role))
    if role is None or body.role not in keycloak_admin.STAFF_ROLES:
        raise HTTPException(422, f"Role must be one of {', '.join(keycloak_admin.STAFF_ROLES)}")
    name = f"{body.first_name.strip()} {body.last_name.strip()}".strip()
    email = (body.email or "").strip().lower() or None
    if body.role == "ADMIN":
        uid, pw = keycloak_admin.create_staff_user(body.username, body.first_name.strip(), body.last_name.strip(),
                                                   email, body.role)
        username, pw_hash = None, None
    else:
        from sqlalchemy import func
        taken = db.scalar(select(User.id).where(User.resort_id == resort.id,
                                                func.lower(User.username) == body.username.lower()))
        if taken:
            raise HTTPException(409, f"A user called '{body.username}' already exists")
        uid, pw = f"{local_auth.SUBJECT_PREFIX}{body.username.lower()}", local_auth.DEFAULT_PASSWORD
        username, pw_hash = body.username, local_auth.hash_password(pw)
    u = User(resort_id=resort.id, identity_provider_subject=uid, display_name=name, is_active=True,
             email=email, created_at=datetime.now().astimezone(), username=username, password_hash=pw_hash)
    db.add(u)
    db.flush()
    db.add(UserRole(user_id=u.id, role_id=role.id))
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=user.user_id, entity_name="users", entity_id=u.id,
                action="STAFF_USER_CREATED", before=None,
                after={"username": body.username, "name": name, "role": body.role, "email": u.email})
    return {"user": _user_access(db, resort, u), "username": body.username, "temporary_password": pw,
            "local_sign_in": pw_hash is not None}


@router.post("/staff-users/{user_id}/reset-password")
def reset_staff_password(user_id: int, db: Session = Depends(get_db),
                         user: CurrentUser = Depends(require_permission("users.manage"))):
    """12 Dec 2026: set a staff member's password back to the default ('muttram@1')."""
    resort = get_resort(db)
    u = db.get(User, user_id)
    if u is None or u.resort_id != resort.id:
        raise HTTPException(404, "User not found")
    if u.password_hash is None:
        raise HTTPException(409, "This user signs in through the administrator sign-in (Keycloak); "
                                 "reset the password there")
    u.password_hash = local_auth.hash_password(local_auth.DEFAULT_PASSWORD)
    write_audit(db, resort_id=resort.id, actor_user_id=user.user_id, entity_name="users", entity_id=u.id,
                action="PASSWORD_RESET", before=None, after={"username": u.username})
    return {"username": u.username, "password": local_auth.DEFAULT_PASSWORD}


@router.delete("/staff-users/{user_id}")
def delete_staff_user(user_id: int, db: Session = Depends(get_db),
                      user: CurrentUser = Depends(require_permission("users.manage"))):
    """Release 1.7.0: the administrator deletes a staff user. The person can no longer sign in, and the user name
    can be given to someone new. A user who never did anything is removed completely; a user whose name is on
    bookings, payments or the audit log is switched off instead, so those records keep their name."""
    from sqlalchemy.exc import IntegrityError
    resort = get_resort(db)
    u = db.get(User, user_id)
    if u is None or u.resort_id != resort.id or u.identity_provider_subject.startswith("app:"):
        raise HTTPException(404, "User not found")
    if u.id == user.user_id:
        raise HTTPException(422, "You cannot delete your own account")
    roles = set(db.scalars(select(Role.role_code).join(UserRole, UserRole.role_id == Role.id)
                           .where(UserRole.user_id == u.id)))
    if "ADMIN" in roles:
        admins = db.scalar(select(func.count()).select_from(User).join(UserRole, UserRole.user_id == User.id)
                           .join(Role, Role.id == UserRole.role_id)
                           .where(User.resort_id == resort.id, User.is_active.is_(True), Role.role_code == "ADMIN"))
        if admins <= 1:
            raise HTTPException(422, "This is the only administrator; add another administrator first")
    local = u.password_hash is not None or u.identity_provider_subject.startswith(local_auth.SUBJECT_PREFIX)
    kc_deleted = False
    if not local and keycloak_admin.configured():
        keycloak_admin.delete_user(u.identity_provider_subject)     # the administrator sign-in account too
        kc_deleted = True
    info = {"name": u.display_name, "username": u.username, "roles": sorted(roles), "email": u.email}
    removed = False
    # A Keycloak account that could not be deleted keeps its row (switched off): removing the row would let the
    # next Keycloak sign-in create the user again.
    if local or kc_deleted:
        try:
            with db.begin_nested():
                db.delete(u)
                db.flush()
            removed = True
        except IntegrityError:          # the name is on bookings, payments or the audit log
            db.expire_all()
            u = db.get(User, user_id)
    if not removed:
        u.is_active = False
        u.password_hash = None
        u.username = None
        if local:       # frees the user name; a Keycloak subject is kept so that sign-in stays refused
            u.identity_provider_subject = f"deleted:{u.id}:{u.identity_provider_subject}"[:200]
        db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=user.user_id, entity_name="users", entity_id=user_id,
                action="STAFF_USER_DELETED", before=info, after={"removed": removed, "switched_off": not removed})
    return {"deleted": True, "removed": removed, "name": info["name"]}


class UserAccessIn(BaseModel):
    # menu code -> GRANT (add), REMOVE (take away) or DEFAULT (as the user's roles say)
    menus: dict[str, str] = Field(min_length=1)


@router.put("/user-access/{user_id}")
def set_user_access(user_id: int, body: UserAccessIn, db: Session = Depends(get_db),
                    user: CurrentUser = Depends(require_permission("users.manage"))):
    from app import menus
    from app.models import UserMenuAccess
    resort = get_resort(db)
    u = db.get(User, user_id)
    if u is None or u.resort_id != resort.id:
        raise HTTPException(404, "User not found")
    current = _user_access(db, resort, u)
    if not current["is_employee"]:
        raise HTTPException(422, "Menus can be given only to resort staff; guests use the guest pages")
    admin = "ADMIN" in current["roles"]
    before, after = {}, {}
    for code, choice in body.menus.items():
        m = menus.BY_CODE.get(code)
        if m is None:
            raise HTTPException(422, f"Unknown menu: {code}")
        choice = choice.upper()
        if choice not in ("GRANT", "REMOVE", "DEFAULT"):
            raise HTTPException(422, "Choose GRANT, REMOVE or DEFAULT for each menu")
        if choice == "GRANT" and not m.grantable and not admin:
            raise HTTPException(422, f"{m.label} can be used only by administrators")
        if choice == "REMOVE" and not m.removable and admin:
            raise HTTPException(422, f"{m.label} cannot be taken away from an administrator")
        state = current["menus"][code]
        want = None if choice == "DEFAULT" else choice == "GRANT"
        if want is not None and want == state["default"]:
            want = None                              # same as the role default: no override needed
        if want == state["override"]:
            continue
        row = db.get(UserMenuAccess, (u.id, code))
        if want is None:
            if row is not None:
                db.delete(row)
        elif row is None:
            db.add(UserMenuAccess(user_id=u.id, menu_code=code, granted=want, updated_by_user_id=user.user_id,
                                  updated_at=datetime.now().astimezone()))
        else:
            row.granted, row.updated_by_user_id, row.updated_at = want, user.user_id, datetime.now().astimezone()
        label = lambda v: "role default" if v is None else ("added" if v else "removed")  # noqa: E731
        before[m.label], after[m.label] = label(state["override"]), label(want)
    db.flush()
    if after:
        write_audit(db, resort_id=resort.id, actor_user_id=user.user_id, entity_name="user_menu_access",
                    entity_id=u.id, action="UPDATE", before={"user": u.display_name, **before},
                    after={"user": u.display_name, **after})
    return _user_access(db, resort, u)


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
