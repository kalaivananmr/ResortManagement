"""Authentication and authorisation.

* Identity: administrators (and guests' older accounts) use OIDC access tokens issued by Keycloak (B3.3), with
  MFA (TOTP) enforced by the identity provider. Since 12 Dec 2026 other staff sign in with a user name and
  password kept by this service (app/services/local_auth.py), without Keycloak.
* Authorisation: realm roles from the token are synchronised to `user_roles`;
  permissions come from `role_permissions` in the database (B6.12.4), so the
  permission matrix is data, not code.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import Permission, Resort, Role, RolePermission, User, UserMenuAccess, UserRole

EMPLOYEE_ROLES = {"RESERVATIONS", "FRONT_DESK", "ACCOUNTS", "ADMIN"}


@dataclass
class CurrentUser:
    user_id: int
    resort_id: int
    subject: str
    username: str
    display_name: str
    email: str | None
    roles: set[str] = field(default_factory=set)
    permissions: set[str] = field(default_factory=set)
    menus: set[str] = field(default_factory=set)     # CR-2: menus this user can open
    app: str | None = None                            # 10 Dec 2026: OWNER / FRONT_DESK Android app (no sign-in)
    local: bool = False                               # 12 Dec 2026: signed in with the service's own password

    @property
    def is_employee(self) -> bool:
        return bool(self.roles & EMPLOYEE_ROLES)


@lru_cache(maxsize=1)
def _jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(settings.jwks_url, cache_keys=True, lifespan=600)


def decode_token(token: str) -> dict:
    try:
        key = _jwks_client().get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=settings.oidc_issuer,
            options={"verify_aud": False, "require": ["exp", "iat", "sub", "iss"]},
            leeway=10,
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {exc}") from exc
    if claims.get("azp") != settings.oidc_client_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token was not issued to this application")
    return claims


def get_resort(db: Session) -> Resort:
    resort = db.scalar(select(Resort).where(Resort.code == settings.resort_code))
    if resort is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Resort is not set up; run the seed command")
    return resort


def _sync_user(db: Session, resort: Resort, claims: dict) -> CurrentUser:
    subject = claims["sub"]
    display = claims.get("name") or claims.get("preferred_username") or subject
    user = db.scalar(
        select(User).where(User.resort_id == resort.id, User.identity_provider_subject == subject)
    )
    if user is None:
        user = User(
            resort_id=resort.id,
            identity_provider_subject=subject,
            display_name=display,
            email=claims.get("email"),
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )
        db.add(user)
        db.flush()
    elif user.display_name != display or user.email != claims.get("email"):
        user.display_name, user.email = display, claims.get("email")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "User account is deactivated")

    token_roles = set(claims.get("realm_access", {}).get("roles", []))
    roles = db.scalars(select(Role).where(Role.resort_id == resort.id)).all()
    wanted = {r.id for r in roles if r.role_code in token_roles}
    current = set(db.scalars(select(UserRole.role_id).where(UserRole.user_id == user.id)).all())
    for rid in wanted - current:
        db.add(UserRole(user_id=user.id, role_id=rid))
    for rid in current - wanted:
        db.query(UserRole).filter_by(user_id=user.id, role_id=rid).delete()
    db.flush()
    return _build_user(db, resort, user, roles, wanted, claims.get("preferred_username", subject))


def _local_user(db: Session, resort: Resort, token: str) -> CurrentUser:
    """12 Dec 2026: a staff member signed in with the booking service's own password (no Keycloak). The roles are
    the ones the administrator gave in the database; an administrator role is never accepted this way."""
    from app.services import local_auth
    user = db.get(User, local_auth.decode_token(token))
    if user is None or user.resort_id != resort.id or user.password_hash is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This sign-in is no longer valid; sign in again")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "User account is deactivated")
    roles = db.scalars(select(Role).where(Role.resort_id == resort.id)).all()
    wanted = set(db.scalars(select(UserRole.role_id).where(UserRole.user_id == user.id)).all())
    wanted -= {r.id for r in roles if r.role_code == "ADMIN"}
    out = _build_user(db, resort, user, roles, wanted, user.username or user.identity_provider_subject)
    out.local = True
    return out


def _build_user(db: Session, resort: Resort, user: User, roles, wanted: set[int], username: str) -> CurrentUser:
    perms = set(
        db.scalars(
            select(Permission.permission_code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id.in_(wanted or {-1}))
        ).all()
    )
    role_codes = {r.role_code for r in roles if r.id in wanted}
    # CR-2: the administrator's per-user menu changes on top of the role defaults.
    from app import menus
    overrides = dict(db.execute(select(UserMenuAccess.menu_code, UserMenuAccess.granted)
                                .where(UserMenuAccess.user_id == user.id)).all())
    access = menus.effective(role_codes, perms, overrides)
    return CurrentUser(
        user_id=user.id,
        resort_id=resort.id,
        subject=user.identity_provider_subject,
        username=username,
        display_name=user.display_name,
        email=user.email,
        roles=role_codes,
        permissions=perms | access.extra_permissions,
        menus=access.menus,
    )


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    from app import menus
    app_key = request.headers.get("X-App-Key", "").strip()
    if app_key:
        # 10 Dec 2026: the owner and front desk Android apps carry a key instead of a signed-in user.
        from app.services import app_keys
        user = app_keys.authenticate(db, get_resort(db), app_key)
        request.state.user = user
        if user.app == "FRONT_DESK" and not app_keys.front_desk_path_allowed(request.url.path):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "The front desk app has no access to this. Use the owner app or the web portal.")
        if user.app == "OWNER" and request.url.path.startswith("/api/admin"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Administration is not available in the owner app. "
                                                           "Use the web portal with an administrator sign-in.")
    else:
        auth = request.headers.get("Authorization", "")
        if not auth.lower().startswith("bearer "):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
        from app.services import local_auth
        token = auth[7:].strip()
        if local_auth.is_local_token(token):
            user = _local_user(db, get_resort(db), token)
        else:
            user = _sync_user(db, get_resort(db), decode_token(token))
        request.state.user = user
    if menus.path_allowed(request.url.path, user.menus) is False:
        owners = " or ".join(m.label for m in menus.menus_for_path(request.url.path))
        if request.url.path.startswith("/api/admin") and "ADMIN" not in user.roles:
            msg = f"Administrator role required (or access to {owners} given in User access configuration)"
        else:
            msg = f"You do not have access to {owners}. Ask the administrator (User access configuration)."
        raise HTTPException(status.HTTP_403_FORBIDDEN, msg)
    return user


def require_permission(code: str):
    def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if code not in user.permissions:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Permission '{code}' required")
        return user

    return checker


def require_employee(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not user.is_employee:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Resort employee role required")
    return user


def require_admin(request: Request, user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """Administrators; or a user the administrator has given the Administration menu this API path belongs to
    (CR-2, user access configuration). get_current_user has already refused paths of menus the user lacks."""
    if "ADMIN" in user.roles:
        return user
    from app import menus
    if menus.path_allowed(request.url.path, user.menus):
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator role required")
