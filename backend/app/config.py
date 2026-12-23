from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Runtime role: no table ownership, cannot bypass constraints (B10).
    database_url: str = "postgresql+psycopg://resort_app_runtime:runtime_dev_pw@localhost:55433/resort"
    # Migration role: used only by Alembic and the seed command.
    migration_database_url: str = "postgresql+psycopg://resort_migrator:migrator_dev_pw@localhost:55433/resort"

    oidc_issuer: str = "http://localhost:8180/realms/lakshmi-resort"
    oidc_jwks_url: str = ""  # defaults to {issuer}/protocol/openid-connect/certs
    oidc_client_id: str = "resort-web"
    # CR-11: staff accounts created from the User access page. The booking service uses its own Keycloak client
    # (client-credentials, user management of this realm only). Empty secret = the feature is switched off.
    keycloak_base_url: str = "http://localhost:8180"        # production: http://keycloak:8080/auth (inside Docker)
    keycloak_realm: str = "lakshmi-resort"
    keycloak_admin_api_client: str = "resort-admin-api"
    keycloak_admin_api_secret: str = "dev-only-keycloak-admin-api-secret"

    resort_code: str = "LAKSHMI"
    cors_origins: str = "http://localhost:5180"

    # Guest verification (A5.5, D-16 decided: OTP only, no customer login account).
    # Secrets below are development defaults; production values come from the environment.
    guest_token_secret: str = "dev-only-guest-token-secret-change-me-32b"
    otp_hmac_secret: str = "dev-only-otp-hmac-secret-change-me-32bytes"
    guest_token_minutes: int = 30
    sms_provider: str = "dummy"        # no SMS provider chosen yet: the dummy sender logs instead of sending
    otp_dev_echo: bool = False         # TEST ENVIRONMENTS ONLY: return the code in the API response
    # 15 Dec 2026: the guest's OTP can go by WhatsApp instead of SMS. "whatsapp" sends the approved Meta
    # AUTHENTICATION template (WHATSAPP_OTP_TEMPLATE, with a copy-code button) from the resort's WhatsApp number.
    otp_channel: str = "sms"           # "sms" or "whatsapp"
    whatsapp_otp_template: str = "otp_code_v1"
    whatsapp_otp_language: str = "en"

    hold_expiry_interval_seconds: int = 30  # B8.10: expire holds every 30-60 s
    outbox_interval_seconds: int = 5        # B8.10: outbox dispatcher every 5-10 s
    # Ask the payment gateway about open payment links and checkout orders (0 = off). Makes UPI and card payments
    # confirm bookings automatically even when webhooks cannot reach the server (office-only installations).
    payment_poll_interval_seconds: int = 60

    # Payments (D-40 decided: Razorpay). Until live keys are configured, the Razorpay
    # SIMULATOR is used: a test checkout page that sends signed Razorpay-format webhooks.
    payment_gateway: str = "simulator"      # "simulator" or "razorpay"
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = "dev-only-razorpay-webhook-secret"
    public_api_url: str = "http://localhost:8010"   # used in links the guest's browser opens
    public_web_url: str = "http://localhost:5180"
    # Phase 8 hardening: per-IP limits (A5.10) use X-Forwarded-For only behind a trusted reverse proxy;
    # otherwise anyone could bypass them by sending a made-up header.
    trust_forwarded_for: bool = False
    email_provider: str = "dummy"           # email service not chosen yet
    # WhatsApp (item 11 decided: Meta WhatsApp Cloud API, number owned by the resort). Until the resort's
    # Meta Business account is set up, the SIMULATOR is used: nothing leaves the server; a simulator page
    # plays the guest's phone and sends signed Meta-format webhooks.
    whatsapp_provider: str = "simulator"    # "simulator" (or "dummy") or "meta"
    whatsapp_api_version: str = "v21.0"
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: str = ""
    whatsapp_app_secret: str = "dev-only-whatsapp-app-secret"      # signs webhooks (X-Hub-Signature-256)
    whatsapp_verify_token: str = "dev-only-whatsapp-verify-token"  # webhook subscription check
    # 12 Dec 2026: the booking form (WhatsApp Flow). Publish app/booking_form.flow.json with
    # `python -m app.whatsapp_flow publish` (needs the WhatsApp Business Account id) and put the flow id here.
    # Empty with the real connection = the chatbot asks for the dates and guests in text, as before.
    whatsapp_business_account_id: str = ""
    whatsapp_booking_flow_id: str = ""

    # D-20: copies of guests' photo IDs are encrypted with this key (Fernet). Production: set ID_COPY_KEY.
    id_copy_key: str = "ZGV2LW9ubHktaWQtY29weS1rZXktY2hhbmdlLW1lITE="

    # Deployment. APP_ENV=production turns on the start-up checks in app/preflight.py (no development secrets,
    # no OTP echo, HTTPS addresses) and switches the payment and WhatsApp simulators off, unless
    # ALLOW_SIMULATORS=true (a pilot or training installation, where no money moves).
    app_env: str = "development"            # "development" or "production"
    allow_simulators: bool = False
    # The seed's sample business data (example GST details, sample promo codes). Production installs set
    # this to false so invoices cannot carry the test GSTIN; the administrator enters the real details.
    seed_sample_data: bool = True

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def simulators_allowed(self) -> bool:
        return not self.is_production or self.allow_simulators

    @property
    def jwks_url(self) -> str:
        return self.oidc_jwks_url or f"{self.oidc_issuer}/protocol/openid-connect/certs"


settings = Settings()
