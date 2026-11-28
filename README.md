# Lakshmi Resort – Booking Management System

Implementation of *Resort Booking Management System Development Specification v2.0*.
**Current state: Phase 2 (Booking engine) complete.** Reports: `reports/Lakshmi_Resort_Phase1_Build_and_Test_Report.docx`, `reports/Lakshmi_Resort_Phase2_Build_and_Test_Report.docx`. Business decisions: `docs/decisions.md` (rooms can be let separately or together).

## Layout
| Folder | Contents |
|---|---|
| `backend/` | FastAPI API, Alembic migrations (`app/migrations`, DDL taken verbatim from spec Part B), seed, pytest suite |
| `frontend/` | React + TypeScript staff/admin portal (OIDC + PKCE against Keycloak) |
| `e2e/` | Playwright end-to-end tests (system Chrome) |
| `infra/keycloak/` | Realm import: roles, `resort-web` client, test users with TOTP |
| `reports/` | Test report (.docx), screenshots, pytest/Playwright results |

## Run
```
docker compose --profile app up -d --build     # db, keycloak, api (migrate + seed), web
```
Guest booking http://localhost:5180/book · Staff portal http://localhost:5180 · API http://localhost:8010/docs · Keycloak http://localhost:8180

Test users (test environment only): `admin1`, `reservations1`, `frontdesk1`, `accounts1`, `guest1`, password `Test@12345`,
plus an authenticator code (TOTP secret = base32 of the `secretData` value in the realm file).

## Test
```
cd backend && python -m venv .venv && .venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest            # resets data to seed first
cd ..\e2e && npm install && npx playwright test
```

## Notes
* The API connects as `resort_app_runtime` (no table ownership); migrations run as `resort_migrator` (spec B10).
* Settings for open business decisions stay NULL, which keeps those features off (spec C2).
* Negative-login tests use `probe1` (pytest) and `probe2` (Playwright) because Keycloak brute-force protection is on.
* OTP codes: no SMS provider yet. `OTP_DEV_ECHO=true` (docker-compose default, test only) returns the code to the page. Set it to false in production.
* Hold expiry runs inside the API every 30 s (`HOLD_EXPIRY_INTERVAL_SECONDS`).
* On this workstation, Windows Application Control blocks Vite's native bundler binary, so the portal is built in Docker.
