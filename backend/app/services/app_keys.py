"""Change request of 10 Dec 2026: the owner and front desk Android apps, which open without a sign-in.

Each app sends its key (built into the APK) in the X-App-Key header. The key is checked against the SHA-256 hash in
app_keys and gives the app's own user:

* OWNER      - the roles Reservations, Front desk and Accounts, and every menu except the Administration group.
* FRONT_DESK - only check-in / check-out (with early check-in, late check-out and ID copies), the food bill, the
               bill (tax invoice) and payment receipts, cash and UPI received at the desk, the UPI QR and WhatsApp
               sharing, and expenses. Every other API path is refused, whatever the menus say (FRONT_DESK_API).

The administrator issues and switches off keys under Administration > User access configuration > Mobile apps,
or with:  python -m app.services.app_keys issue OWNER   (prints the new key once).
"""
from __future__ import annotations

import hashlib
import re
import secrets
import sys
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import menus
from app.models import Permission, Resort, Role, RolePermission, User
from app.services.audit import write_audit

APPS = {
    "OWNER": {"name": "Owner app", "label": "Lakshmi Owner"},
    "FRONT_DESK": {"name": "Front desk app", "label": "Lakshmi Front Desk"},
}
OWNER_ROLES = {"RESERVATIONS", "FRONT_DESK", "ACCOUNTS"}

FRONT_DESK_PERMISSIONS = {
    "booking.view_all", "booking.check_in_out", "booking.amend", "payment.record_offline", "payment_link.manage",
    "invoice.issue", "id_document.view", "expenses.enter",
}
FRONT_DESK_MENUS = {"front_desk", "expenses"}
_REF = r"[^/]+"
FRONT_DESK_API = [re.compile(p + r"/?$") for p in (
    r"/api/me",
    r"/api/staff/front-desk",
    r"/api/staff/late-arrivals",
    rf"/api/staff/bookings/{_REF}",
    rf"/api/staff/bookings/{_REF}/(check-in|check-out|early-check-in|late-check-out|no-show|guests|contact)",
    rf"/api/staff/bookings/{_REF}/(meals|offline-payments|upi-qr|upi-qr/send|share-whatsapp|invoice|id-copies)",
    rf"/api/staff/bookings/{_REF}/guests/\d+/id-copy",
    rf"/api/staff/bookings/{_REF}/receipts/\d+",
    r"/api/staff/id-copies/\d+",
    r"/api/staff/invoices/\d+(/print)?",
    r"/api/staff/expenses",
    r"/api/staff/expenses/\d+/void",
)]


def front_desk_path_allowed(path: str) -> bool:
    return any(p.match(path) for p in FRONT_DESK_API)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def app_user(db: Session, resort: Resort, app: str) -> User:
    """The app's own user (one per app), so every action is recorded against "Owner app" or "Front desk app"."""
    subject = f"app:{app}"
    user = db.scalar(select(User).where(User.resort_id == resort.id, User.identity_provider_subject == subject))
    if user is None:
        user = User(resort_id=resort.id, identity_provider_subject=subject, display_name=APPS[app]["name"],
                    email=None, is_active=True, created_at=_now())
        db.add(user)
        db.flush()
    return user


def issue(db: Session, resort: Resort, app: str, actor: int | None) -> dict:
    """A new key for the app; the app's previous key stops working. The key is shown only this once."""
    if app not in APPS:
        raise HTTPException(422, f"Unknown app {app}; use OWNER or FRONT_DESK")
    user = app_user(db, resort, app)
    db.execute(text("UPDATE resort_app.app_keys SET revoked_at = now(), revoked_by_user_id = :u "
                    "WHERE resort_id = :r AND app_code = :a AND revoked_at IS NULL"),
               {"u": actor, "r": resort.id, "a": app})
    key = "lrk_" + secrets.token_urlsafe(32)
    kid = db.execute(text(
        "INSERT INTO resort_app.app_keys (resort_id, app_code, user_id, key_hash, key_hint, created_by_user_id) "
        "VALUES (:r, :a, :u, :h, :t, :c) RETURNING id"),
        {"r": resort.id, "a": app, "u": user.id, "h": _hash(key), "t": key[-4:], "c": actor}).scalar()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="app_keys", entity_id=kid,
                action="ISSUE", before=None, after={"app": app, "hint": key[-4:]})
    return {"app": app, "key": key, "hint": key[-4:]}


def revoke(db: Session, resort: Resort, app: str, actor: int | None) -> dict:
    kid = db.execute(text("UPDATE resort_app.app_keys SET revoked_at = now(), revoked_by_user_id = :u "
                          "WHERE resort_id = :r AND app_code = :a AND revoked_at IS NULL RETURNING id"),
                     {"u": actor, "r": resort.id, "a": app}).scalar()
    if kid is None:
        raise HTTPException(409, "This app has no key in use")
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="app_keys", entity_id=kid,
                action="REVOKE", before=None, after={"app": app})
    return {"app": app, "revoked": True}


def status_list(db: Session, resort: Resort) -> list[dict]:
    out = []
    for app, meta in APPS.items():
        r = db.execute(text("SELECT key_hint, created_at, last_used_at FROM resort_app.app_keys WHERE resort_id = :r "
                            "AND app_code = :a AND revoked_at IS NULL"), {"r": resort.id, "a": app}).first()
        out.append({"app": app, "name": meta["label"], "active": r is not None,
                    "hint": r.key_hint if r else None, "issued_at": r.created_at if r else None,
                    "last_used_at": r.last_used_at if r else None,
                    "access": ("Every menu except Administration" if app == "OWNER" else
                               "Front desk (check-in, check-out, food bill, bill, cash and UPI received) and "
                               "Expenses only")})
    return out


def authenticate(db: Session, resort: Resort, key: str):
    """The CurrentUser of the app whose key this is, or 401."""
    from app.auth import CurrentUser
    row = db.execute(text("SELECT k.id, k.app_code, k.user_id, k.last_used_at, u.is_active "
                          "FROM resort_app.app_keys k JOIN resort_app.users u ON u.id = k.user_id "
                          "WHERE k.key_hash = :h AND k.resort_id = :r AND k.revoked_at IS NULL"),
                     {"h": _hash(key.strip()), "r": resort.id}).first()
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "This app's key has been switched off or is wrong. Ask the administrator for the new app.")
    if not row.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "User account is deactivated")
    if row.last_used_at is None or row.last_used_at < _now() - timedelta(minutes=5):
        db.execute(text("UPDATE resort_app.app_keys SET last_used_at = now() WHERE id = :i"), {"i": row.id})
    app = row.app_code
    if app == "OWNER":
        roles = OWNER_ROLES
        role_ids = set(db.scalars(select(Role.id).where(Role.resort_id == resort.id,
                                                        Role.role_code.in_(roles))).all())
        perms = set(db.scalars(select(Permission.permission_code)
                               .join(RolePermission, RolePermission.permission_id == Permission.id)
                               .where(RolePermission.role_id.in_(role_ids or {-1}))).all())
        access = menus.effective(roles, perms, {})
        menu_codes = {c for c in access.menus if menus.BY_CODE[c].group != "Administration"}
    else:
        roles = {"FRONT_DESK"}
        perms = set(FRONT_DESK_PERMISSIONS)
        menu_codes = set(FRONT_DESK_MENUS)
    return CurrentUser(user_id=row.user_id, resort_id=resort.id, subject=f"app:{app}", username=f"app:{app}",
                       display_name=APPS[app]["label"], email=None, roles=set(roles), permissions=perms,
                       menus=menu_codes, app=app)


def main(argv: list[str]) -> int:
    """python -m app.services.app_keys issue OWNER|FRONT_DESK  /  revoke OWNER|FRONT_DESK  /  status"""
    from app.auth import get_resort
    from app.db import SessionLocal
    if not argv or argv[0] not in ("issue", "revoke", "status") or (argv[0] != "status" and len(argv) < 2):
        print(main.__doc__)
        return 2
    with SessionLocal() as db:
        resort = get_resort(db)
        if argv[0] == "status":
            for s in status_list(db, resort):
                print(f"{s['app']}: {'in use, ends ' + s['hint'] if s['active'] else 'no key'}")
            return 0
        out = (issue if argv[0] == "issue" else revoke)(db, resort, argv[1].upper(), None)
        db.commit()
        print(out["key"] if argv[0] == "issue" else f"{out['app']} key switched off")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
