# Lakshmi Resort – Booking Management System

Implementation of *Resort Booking Management System Development Specification v2.0*.
**Current state: release 1.2.0: all 8 phases, the version 1.1 change requests (1 Dec 2026), the change requests of 4 Dec 2026, and a production installation for Windows (`deploy/`).** Reports for Phases 1-8 and v1.1 are in `reports/`. Business decisions: `docs/decisions.md`.

## Layout
| Folder | Contents |
|---|---|
| `backend/` | FastAPI API, Alembic migrations (`app/migrations`, DDL taken verbatim from spec Part B), seed, pytest suite |
| `frontend/` | React + TypeScript staff/admin portal (OIDC + PKCE against Keycloak) |
| `e2e/` | Playwright end-to-end tests (system Chrome) |
| `infra/keycloak/` | Realm import for development: roles, `resort-web` client, test users with TOTP |
| `deploy/` | Production installation for a Windows server: compose file, HTTPS proxy, production realm, double-click tools, Deployment Guide |
| `reports/` | Test report (.docx), screenshots, pytest/Playwright results |

## Production (the resort's Windows server)
Everything for a real installation is in `deploy/`: start with `deploy/Lakshmi_Resort_Deployment_Guide_v1.2.docx` (written for a non-technical reader), then `deploy/Install.cmd`. `deploy/README.md` is the technician's summary. The development set-up below must never be used for the resort.

## Run (development and test)
```
docker compose --profile app up -d --build     # db, keycloak, api (migrate + seed), web
```
Guest booking http://localhost:5180/book · Staff portal http://localhost:5180 · API http://localhost:8010/docs · Keycloak http://localhost:8180

Test users (test environment only): `admin1`, `reservations1`, `frontdesk1`, `accounts1`, `guest1`, password `Test@12345`,
plus an authenticator code (TOTP secret = base32 of the `secretData` value in the realm file).

## Test
```
cd backend && python -m venv .venv && .venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest            # own fresh database resort_test, seeded; background jobs off
cd ..\e2e && npm install && npx playwright test
```

## Notes
* The API connects as `resort_app_runtime` (no table ownership); migrations run as `resort_migrator` (spec B10).
* Settings for open business decisions stay NULL, which keeps those features off (spec C2).
* Negative-login tests use `probe1` (pytest) and `probe2` (Playwright) because Keycloak brute-force protection is on.
* Payments: Razorpay (D-40). Until keys are set (`PAYMENT_GATEWAY=razorpay`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`) the built-in **Razorpay simulator** is used: a test checkout page plus signed Razorpay-format webhooks. No money moves. Webhook URL: `/api/webhooks/payments/razorpay`.
* WhatsApp, email and SMS use dummy senders until providers are configured; messages appear under Administration > Message outbox.
* Copies of guests' photo IDs are encrypted with ID_COPY_KEY (Fernet; dev default in config.py: set a real key in production) and deleted after the retention days set by the administrator.
* OTP codes: no SMS provider yet. `OTP_DEV_ECHO=true` (docker-compose default, test only) returns the code to the page. Set it to false in production.
* Hold expiry runs inside the API every 30 s (`HOLD_EXPIRY_INTERVAL_SECONDS`).
* On this workstation, Windows Application Control blocks Vite's native bundler binary, so the portal is built in Docker.
* Backend tests run on their own database (`resort_test`, recreated each run) with background jobs off; each test has a 2-minute limit and a lock dump is written to `reports/lock-dump-<test>.txt` if one stalls. PostgreSQL logs lock waits over 1 s.
* Food (Phase 6): the administrator keeps the menu under Administration > Food menu (up to nine options per meal, arrival/departure-day switches, dated prices). The kitchen meal sheet is in the staff menu next to Reports. Seeded menu and prices are sample data from spec A8.1.
* WhatsApp (Phase 7): until the resort's Meta account is connected (`WHATSAPP_PROVIDER=meta`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`), the **WhatsApp simulator** at http://localhost:5180/wa-sim plays the guest's phone (signed Meta-format webhooks to `/api/webhooks/whatsapp`). Staff use the WhatsApp inbox; the administrator edits approved answers and message wording under Administration > Chatbot & messages. WhatsApp messages about bookings need the guest's opt-in; otherwise email is used.
* Customer area (Phase 8): http://localhost:5180/my (OTP sign-in; installable on phones). Administration adds Discounts, Privacy & retention and System health.
* Backups (D-37): the database archives WAL to the `dbbackups` volume (at least every 5 minutes). Run `infra/backup/base_backup.sh` daily and `infra/backup/restore_test.sh` at least every quarter; results appear on System health. In production keep the backup volume off-site.
* Load test: `backend/.venv/Scripts/python backend/scripts/load_test.py` (50 users; results in `reports/load-test.json`). Start the API with `API_WORKERS=4` for production-like numbers; with the payment simulator the API defaults to one worker (the simulator keeps test orders in memory).
* Per-IP limits use `X-Forwarded-For` only when `TRUST_FORWARDED_FOR=true` (set it only behind the resort's own reverse proxy).
