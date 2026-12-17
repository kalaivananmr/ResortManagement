"""Production start-up checks (deploy/, APP_ENV=production): the API must refuse development secrets and
test shortcuts, and must start with a properly configured installation."""
import base64
import os

import pytest

from app.config import Settings
from app import preflight

GOOD = dict(
    app_env="production",
    database_url="postgresql+psycopg://resort_app_runtime:a1b2c3d4e5f6a7b8c9d0@db:5432/resort",
    migration_database_url="postgresql+psycopg://resort_migrator:f6e5d4c3b2a1f6e5d4c3@db:5432/resort",
    oidc_issuer="https://book.example.in/auth/realms/lakshmi-resort",
    public_api_url="https://book.example.in", public_web_url="https://book.example.in",
    guest_token_secret="g" * 64, otp_hmac_secret="o" * 64,
    id_copy_key=base64.urlsafe_b64encode(os.urandom(32)).decode(),
    otp_dev_echo=False,
    payment_gateway="razorpay", razorpay_key_id="rzp_live_x", razorpay_key_secret="s" * 24,
    razorpay_webhook_secret="w" * 24,
    whatsapp_provider="dummy",
    keycloak_admin_api_secret="k" * 40,
)


def make(**over) -> Settings:
    return Settings(_env_file=None, **{**GOOD, **over})


def test_development_is_not_checked():
    assert preflight.problems(Settings(_env_file=None, app_env="development")) == []


def test_good_production_settings_pass():
    assert preflight.problems(make()) == []


def test_development_defaults_are_refused():
    found = " | ".join(preflight.problems(Settings(_env_file=None, app_env="production")))
    for text in ("GUEST_TOKEN_SECRET", "OTP_HMAC_SECRET", "ID_COPY_KEY", "DATABASE_URL", "MIGRATION_DATABASE_URL",
                 "PUBLIC_WEB_URL must be an https", "PAYMENT_GATEWAY is 'simulator'"):
        assert text in found


@pytest.mark.parametrize("over, expected", [
    ({"otp_dev_echo": True}, "OTP_DEV_ECHO"),
    ({"keycloak_admin_api_secret": "dev-only-keycloak-admin-api-secret"}, "KEYCLOAK_ADMIN_API_SECRET"),
    ({"public_web_url": "http://book.example.in"}, "PUBLIC_WEB_URL"),
    ({"guest_token_secret": "short"}, "GUEST_TOKEN_SECRET is too short"),
    ({"id_copy_key": "not-a-key"}, "ID_COPY_KEY is not a valid key"),
    ({"razorpay_key_secret": ""}, "RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET"),
    ({"razorpay_webhook_secret": "dev-only-razorpay-webhook-secret"}, "RAZORPAY_WEBHOOK_SECRET"),
    ({"whatsapp_provider": "meta"}, "WHATSAPP_PHONE_NUMBER_ID"),
    ({"payment_gateway": "paypal"}, "not known"),
])
def test_each_unsafe_setting_is_reported(over, expected):
    assert any(expected in p for p in preflight.problems(make(**over)))


def test_pilot_mode_needs_explicit_permission():
    assert any("simulator" in p for p in preflight.problems(make(payment_gateway="simulator")))
    assert preflight.problems(make(payment_gateway="simulator", allow_simulators=True)) == []


def test_simulators_off_in_production_unless_allowed():
    assert make().simulators_allowed is False
    assert make(allow_simulators=True).simulators_allowed is True
    assert Settings(_env_file=None, app_env="development").simulators_allowed is True


def test_staff_accounts_link_may_be_left_unset():
    """CR-11: without the secret the User access page cannot create accounts, but the system still starts."""
    assert preflight.problems(make(keycloak_admin_api_secret="")) == []
