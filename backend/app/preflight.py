"""Start-up checks for a production installation (APP_ENV=production).

    python -m app.preflight      # exits 1 and lists every problem; run by the container before migrations

In development nothing is checked. In production the API refuses to start while any development default
is still in use, so a resort can never go live with a published secret or with the test-only shortcuts on.
"""
import base64
import sys

from app.config import Settings, settings

DEV_DEFAULTS = {
    "GUEST_TOKEN_SECRET": "dev-only-guest-token-secret-change-me-32b",
    "OTP_HMAC_SECRET": "dev-only-otp-hmac-secret-change-me-32bytes",
    "ID_COPY_KEY": "ZGV2LW9ubHktaWQtY29weS1rZXktY2hhbmdlLW1lITE=",
    "RAZORPAY_WEBHOOK_SECRET": "dev-only-razorpay-webhook-secret",
    "WHATSAPP_APP_SECRET": "dev-only-whatsapp-app-secret",
    "WHATSAPP_VERIFY_TOKEN": "dev-only-whatsapp-verify-token",
    "KEYCLOAK_ADMIN_API_SECRET": "dev-only-keycloak-admin-api-secret",
}
DEV_DB_PASSWORDS = ("runtime_dev_pw", "migrator_dev_pw")


def problems(s: Settings = settings) -> list[str]:
    if not s.is_production:
        return []
    out = []

    def secret(env: str, value: str, min_len: int = 32) -> None:
        if not value or value == DEV_DEFAULTS.get(env):
            out.append(f"{env} is not set (the development default is still in use)")
        elif len(value) < min_len:
            out.append(f"{env} is too short (at least {min_len} characters)")

    secret("GUEST_TOKEN_SECRET", s.guest_token_secret)
    secret("OTP_HMAC_SECRET", s.otp_hmac_secret)
    if s.id_copy_key == DEV_DEFAULTS["ID_COPY_KEY"]:
        out.append("ID_COPY_KEY is not set (the development default is still in use)")
    else:
        try:
            if len(base64.urlsafe_b64decode(s.id_copy_key.encode())) != 32:
                raise ValueError
        except ValueError:
            out.append("ID_COPY_KEY is not a valid key (32 bytes, URL-safe base64)")
    for name, url in (("DATABASE_URL", s.database_url), ("MIGRATION_DATABASE_URL", s.migration_database_url)):
        if any(pw in url for pw in DEV_DB_PASSWORDS):
            out.append(f"{name} uses a development database password")
    if s.keycloak_admin_api_secret:   # empty = staff accounts are added with the installation tools only
        secret("KEYCLOAK_ADMIN_API_SECRET", s.keycloak_admin_api_secret, 24)
    if s.otp_dev_echo:
        out.append("OTP_DEV_ECHO must be false in production (it shows guests' one-time codes on the page)")
    for name, url in (("PUBLIC_WEB_URL", s.public_web_url), ("PUBLIC_API_URL", s.public_api_url),
                      ("OIDC_ISSUER", s.oidc_issuer)):
        if not url.startswith("https://"):
            out.append(f"{name} must be an https:// address")
    if s.payment_gateway == "razorpay":
        if not (s.razorpay_key_id and s.razorpay_key_secret):
            out.append("RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are required with PAYMENT_GATEWAY=razorpay")
        secret("RAZORPAY_WEBHOOK_SECRET", s.razorpay_webhook_secret, 16)
    elif s.payment_gateway == "simulator":
        if not s.allow_simulators:
            out.append("PAYMENT_GATEWAY is 'simulator': set the Razorpay keys and PAYMENT_GATEWAY=razorpay, "
                       "or set ALLOW_SIMULATORS=true for a pilot installation where no money moves")
    else:
        out.append(f"PAYMENT_GATEWAY '{s.payment_gateway}' is not known (use razorpay)")
    if s.whatsapp_provider == "meta":
        if not (s.whatsapp_phone_number_id and s.whatsapp_access_token):
            out.append("WHATSAPP_PHONE_NUMBER_ID and WHATSAPP_ACCESS_TOKEN are required with WHATSAPP_PROVIDER=meta")
        secret("WHATSAPP_APP_SECRET", s.whatsapp_app_secret, 16)
        secret("WHATSAPP_VERIFY_TOKEN", s.whatsapp_verify_token, 16)
    return out


def check() -> None:
    """Raise if the installation is not safe to run (called by the API at start-up)."""
    found = problems()
    if found:
        raise RuntimeError("Production start-up checks failed:\n  - " + "\n  - ".join(found))


def main() -> int:
    found = problems()
    if not settings.is_production:
        print("preflight: APP_ENV is not production; no checks")
        return 0
    if found:
        print("PRODUCTION START-UP CHECKS FAILED. Fix these settings in production.env, then start again:",
              file=sys.stderr)
        for p in found:
            print(f"  - {p}", file=sys.stderr)
        return 1
    mode = "PILOT (simulators on, no money moves)" if settings.payment_gateway == "simulator" else "LIVE"
    print(f"preflight: production checks passed; payments {mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
