"""Staff accounts created from the administrator's User access page (CR-11, 8 Dec 2026).

The booking service signs in to Keycloak as its own service account (client `resort-admin-api`, client-credentials
grant). That client has only the realm-management roles needed to manage users of this realm (manage-users,
view-users, query-users, view-realm to read roles), never the master administrator. The client and its secret are
created by the installation tools ("lakshmi sync-signin" on Linux, Start.cmd / Update.cmd on Windows); without the
secret the page says to use those tools instead.

A new staff member gets a temporary password (shown once to the administrator) and must choose a new password and
set up the authenticator app at the first sign-in, exactly like accounts made with the installation tools.
"""
from __future__ import annotations

import secrets

import httpx
from fastapi import HTTPException

from app.config import settings

STAFF_ROLES = ("RESERVATIONS", "FRONT_DESK", "ACCOUNTS", "ADMIN")
_CHARS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def configured() -> bool:
    return bool(settings.keycloak_admin_api_secret)


def temp_password() -> str:
    """Meets the realm password policy: 10+ characters, upper case, digit, special character."""
    return "Lr-" + "".join(secrets.choice(_CHARS) for _ in range(10)) + "7"


def _base() -> str:
    return settings.keycloak_base_url.rstrip("/")


def _client() -> httpx.Client:
    if not configured():
        raise HTTPException(409, "Staff accounts cannot be created from this page yet: the sign-in service link is "
                                 "not set up. On the server run 'sudo lakshmi sync-signin' (Linux) or Start.cmd "
                                 "(Windows), or add the person with 'sudo lakshmi add-staff'.")
    try:
        r = httpx.post(f"{_base()}/realms/{settings.keycloak_realm}/protocol/openid-connect/token", timeout=10,
                       data={"grant_type": "client_credentials", "client_id": settings.keycloak_admin_api_client,
                             "client_secret": settings.keycloak_admin_api_secret})
    except httpx.HTTPError as e:
        raise HTTPException(503, f"The sign-in service cannot be reached: {e}") from e
    if r.status_code != 200:
        raise HTTPException(503, "The booking service could not sign in to the sign-in service (check the "
                                 "resort-admin-api client and its secret with 'sudo lakshmi sync-signin')")
    return httpx.Client(base_url=f"{_base()}/admin/realms/{settings.keycloak_realm}", timeout=15,
                        headers={"Authorization": f"Bearer {r.json()['access_token']}"})


def create_staff_user(username: str, first_name: str, last_name: str, email: str | None, role: str) -> tuple[str, str]:
    """Create the account with a temporary password and the role. Returns (Keycloak user id, temporary password)."""
    if role not in STAFF_ROLES:
        raise HTTPException(422, f"Role must be one of {', '.join(STAFF_ROLES)}")
    pw = temp_password()
    body = {"username": username, "enabled": True, "firstName": first_name, "lastName": last_name,
            "requiredActions": ["UPDATE_PASSWORD", "CONFIGURE_TOTP"],
            "credentials": [{"type": "password", "value": pw, "temporary": True}]}
    if email:
        body |= {"email": email, "emailVerified": True}
    with _client() as kc:
        r = kc.post("/users", json=body)
        if r.status_code == 409:
            raise HTTPException(409, f"A user called '{username}' (or with that e-mail address) already exists")
        if r.status_code != 201:
            raise HTTPException(502, f"The sign-in service refused the new user: {_err(r)}")
        uid = r.headers["Location"].rstrip("/").rsplit("/", 1)[-1]
        rr = kc.get(f"/roles/{role}")
        ok = rr.status_code == 200 and kc.post(f"/users/{uid}/role-mappings/realm", json=[rr.json()]).status_code == 204
        if not ok:
            kc.delete(f"/users/{uid}")     # do not leave an account without a role behind
            raise HTTPException(502, f"The role {role} could not be given; the account was not created")
    return uid, pw


def delete_user(uid: str) -> None:
    with _client() as kc:
        kc.delete(f"/users/{uid}")


def _err(r: httpx.Response) -> str:
    try:
        j = r.json()
        return j.get("errorMessage") or j.get("error_description") or j.get("error") or r.text
    except ValueError:
        return r.text[:200]
