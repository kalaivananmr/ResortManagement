"""Staff sign-in without Keycloak (change request of 12 Dec 2026, third).

Staff other than administrators have a user name and a password kept here (scrypt hash in users.password_hash).
Every new staff account starts with DEFAULT_PASSWORD; the person may change it (Change password in the top bar) and
the administrator can set it back to the default from User access configuration. Administrators keep signing in
through Keycloak with the authenticator app.

A successful sign-in returns a session token (HS256, issuer ISSUER) that the portal sends as a bearer token, like the
Keycloak token. The token carries only the user id; roles and menus are read from the database on every request,
so a change by the administrator, or switching the account off, applies at once.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException, status

from app.config import settings

DEFAULT_PASSWORD = "muttram@1"
ISSUER = "lakshmi-resort-local"
SUBJECT_PREFIX = "local:"
SESSION_HOURS = 12

# Wrong passwords: at most 10 per user name (and 30 per address) in 15 minutes.
_WINDOW = 900
_fails: dict[str, deque] = defaultdict(deque)


def _key() -> bytes:
    """The signing key, derived from the server's guest token secret (set per installation) for this use only."""
    return hmac.new(settings.guest_token_secret.encode(), b"staff-session-v1", hashlib.sha256).digest()


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str | None) -> bool:
    try:
        algo, n, r, p, salt, dk = (stored or "").split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(bytes.fromhex(dk)))
        return hmac.compare_digest(got, bytes.fromhex(dk))
    except (ValueError, TypeError):
        return False


def issue_token(user_id: int, username: str) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=SESSION_HOURS)
    token = jwt.encode({"iss": ISSUER, "sub": f"{SUBJECT_PREFIX}{user_id}", "preferred_username": username,
                        "iat": now, "exp": exp}, _key(), algorithm="HS256")
    return token, SESSION_HOURS * 3600


def is_local_token(token: str) -> bool:
    try:
        return jwt.get_unverified_header(token).get("alg") == "HS256"
    except jwt.PyJWTError:
        return False


def decode_token(token: str) -> int:
    """The user id in a session token, or 401."""
    try:
        claims = jwt.decode(token, _key(), algorithms=["HS256"], issuer=ISSUER,
                            options={"require": ["exp", "iat", "sub", "iss"]}, leeway=10)
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {exc}") from exc
    sub = str(claims["sub"])
    if not sub.startswith(SUBJECT_PREFIX) or not sub[len(SUBJECT_PREFIX):].isdigit():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    return int(sub[len(SUBJECT_PREFIX):])


def check_throttle(username: str, ip: str | None) -> None:
    now = time.monotonic()
    for k, limit in ((f"u:{username.lower()}", 10), (f"ip:{ip}", 30)):
        q = _fails[k]
        while q and q[0] < now - _WINDOW:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                "Too many wrong passwords. Wait 15 minutes, or ask the administrator to reset it.")


def note_failure(username: str, ip: str | None) -> None:
    now = time.monotonic()
    _fails[f"u:{username.lower()}"].append(now)
    _fails[f"ip:{ip}"].append(now)


def clear_failures(username: str) -> None:
    _fails.pop(f"u:{username.lower()}", None)
