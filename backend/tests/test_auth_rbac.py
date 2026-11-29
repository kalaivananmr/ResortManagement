"""Identity provider, MFA and role-based access (A2.1, B10, B8.11).

Negative login tests use the dedicated probe1 account: Keycloak brute-force
protection (kept on) locks an account after rapid failed attempts."""
import pytest

from tests.idp import token_request, totp_now


def test_staff_login_with_password_and_otp_succeeds():
    """Positive control: the same account logs in when password AND TOTP are correct."""
    import time
    r = token_request("probe1", otp=totp_now("probe1"))
    for _ in range(4):
        # Keycloak refuses a code already used in this 30 s window, and briefly locks the account after the
        # quick failed attempts of a test run moments earlier (brute-force protection, kept on): try the next code.
        if r.status_code == 200:
            break
        time.sleep(31 - (time.time() % 30))
        r = token_request("probe1", otp=totp_now("probe1"))
    assert r.status_code == 200 and r.json()["access_token"]


def test_staff_login_without_otp_is_rejected():
    """Staff MFA: password alone is not enough (A2.1, B10)."""
    r = token_request("probe1")
    assert r.status_code == 401
    assert r.json()["error"] == "invalid_grant"


def test_staff_login_with_wrong_otp_is_rejected():
    r = token_request("probe1", otp="000000")
    assert r.status_code == 401


def test_wrong_password_is_rejected():
    r = token_request("probe1", password="Wrong@12345", otp="123456")
    assert r.status_code == 401


def test_no_token_returns_401(client):
    assert client.get("/api/me").status_code == 401


def test_tampered_token_returns_401(client, tokens):
    t = tokens["admin1"]
    bad = t[:-4] + ("AAAA" if not t.endswith("AAAA") else "BBBB")
    assert client.get("/api/me", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_roles_come_from_identity_provider(client, h):
    me = client.get("/api/me", headers=h["frontdesk1"]).json()
    assert me["roles"] == ["FRONT_DESK"]
    assert "booking.check_in_out" in me["permissions"]
    assert "config.manage" not in me["permissions"]
    assert "booking.change_dates" not in me["permissions"]


def test_only_admin_has_change_dates_permission(client, h):
    """D-17j / B8.5: booking.change_dates is granted to the Administrator role only."""
    for user in ("reservations1", "frontdesk1", "accounts1", "guest1"):
        assert "booking.change_dates" not in client.get("/api/me", headers=h[user]).json()["permissions"]
    assert "booking.change_dates" in client.get("/api/me", headers=h["admin1"]).json()["permissions"]


@pytest.mark.parametrize("path", ["/api/staff/overview", "/api/admin/configuration", "/api/admin/audit-logs"])
def test_db061_guest_cannot_call_staff_or_admin_endpoints(client, h, path):
    """DB-061 / A16-29a: guest accounts receive HTTP 403 on /staff and /admin."""
    assert client.get(path, headers=h["guest1"]).status_code == 403


@pytest.mark.parametrize("user", ["reservations1", "frontdesk1", "accounts1"])
def test_employees_can_use_staff_but_not_admin(client, h, user):
    """A2.1: configure any parameter -> Administrator only."""
    assert client.get("/api/staff/overview", headers=h[user]).status_code == 200
    assert client.get("/api/admin/configuration", headers=h[user]).status_code == 403
    assert client.put("/api/admin/configuration/1", json={}, headers=h[user]).status_code == 403


def test_admin_can_use_admin_endpoints(client, h):
    assert client.get("/api/admin/configuration", headers=h["admin1"]).status_code == 200
    assert client.get("/api/admin/access", headers=h["admin1"]).status_code == 200


def test_users_are_provisioned_from_identity_provider(client, h):
    users = client.get("/api/admin/access", headers=h["admin1"]).json()["users"]
    names = {u["display_name"]: u["roles"] for u in users}
    assert names["Asha Admin"] == ["ADMIN"]
    assert names["Gita Guest"] == ["GUEST"]
