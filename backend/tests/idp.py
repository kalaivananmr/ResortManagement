"""Helpers to obtain real Keycloak tokens for test users (password + TOTP)."""
import base64
import time

import httpx
import pyotp

from app.config import settings

PASSWORD = "Test@12345"
# Seeded TOTP secrets (infra/keycloak/realm-lakshmi-resort.json). Keycloak uses the raw
# secret bytes as the HMAC key, so authenticator apps receive base32(secret).
TOTP_SECRETS = {
    "admin1": "LakshmiAdminTotp0001",
    "reservations1": "LakshmiResvTotp00002",
    "frontdesk1": "LakshmiDeskTotp00003",
    "accounts1": "LakshmiAcctTotp00004",
    "guest1": "LakshmiGuestTotp0005",
    "probe1": "LakshmiProbeTotp0006",  # used only by negative login tests
}

_cache: dict[str, str] = {}


def totp_now(username: str) -> str:
    key = base64.b32encode(TOTP_SECRETS[username].encode()).decode()
    return pyotp.TOTP(key).now()


def token_request(username: str, password: str = PASSWORD, otp: str | None = None) -> httpx.Response:
    data = {"grant_type": "password", "client_id": settings.oidc_client_id, "username": username,
            "password": password, "scope": "openid"}
    if otp is not None:
        data["totp"] = otp
    return httpx.post(f"{settings.oidc_issuer}/protocol/openid-connect/token", data=data, timeout=20)


def get_token(username: str) -> str:
    """Password + current TOTP code. Keycloak forbids re-using a code, so on
    rejection wait for the next 30-second window and retry once."""
    if username in _cache:
        return _cache[username]
    for _ in range(3):
        r = token_request(username, otp=totp_now(username))
        if r.status_code == 200:
            _cache[username] = r.json()["access_token"]
            return _cache[username]
        time.sleep(31 - (time.time() % 30))
    raise RuntimeError(f"Login failed for {username}: {r.status_code} {r.text}")
