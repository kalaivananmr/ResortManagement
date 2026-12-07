# Production deployment (Windows server)

**Start with `Lakshmi_Resort_Deployment_Guide_v1.2.docx` in this folder.** It is written for the person at the resort and covers everything step by step. This page is a short summary for a technician.

## What runs
One Windows 10/11 Pro computer with Docker Desktop runs everything. Docker Compose project `lakshmi-resort-prod` (`docker-compose.yml` here):

| Service | Role |
|---|---|
| `proxy` (Caddy) | The only published ports: 80 and 443 (tcp and udp). HTTPS via Let's Encrypt (`TLS_MODE=<email>`) or its own CA (`TLS_MODE=internal`, office only). `/api` goes to api, `/auth` goes to keycloak, everything else to web. `/auth/admin` is refused from public IP addresses. |
| `web` | React portal, built with same-origin API and OIDC addresses |
| `api` | FastAPI. On start: `python -m app.preflight` (refuses development secrets and test shortcuts when `APP_ENV=production`), migrations, seed (no sample GST details or promo codes) |
| `keycloak` | Keycloak 26 in production mode on PostgreSQL, under `/auth`. Realm `keycloak/realm-lakshmi-resort.json`: no test users, no password grant, TOTP required |
| `db` | PostgreSQL 16 (`resort` and `keycloak` databases), WAL archived every 5 minutes or less |

Settings and secrets: `C:\ProgramData\LakshmiResort\production.env`, written by the installer (outside the program folder, so a new release can replace this folder).

## Tools (double-click)
`Install.cmd` (as administrator) · `Start.cmd` · `Stop.cmd` · `Status.cmd` · `Add-Staff-User.cmd` · `Backup-Now.cmd` · `Restore.cmd` (as administrator) · `Restore-Test.cmd` · `Update.cmd` · `Export-Certificate.cmd` · `Register-Backup-Task.cmd` · `Collect-Logs.cmd`. The PowerShell scripts are in `scripts/` and work with Windows PowerShell 5.1.

## Modes
* **Pilot** (`PAYMENT_GATEWAY=simulator`, `ALLOW_SIMULATORS=true`): practice payment page, no money moves.
* **Live** (`PAYMENT_GATEWAY=razorpay` plus keys): the simulator routes are switched off.
* Guests' online self-booking needs an SMS provider for OTP codes. Only the `dummy` sender exists so far, so in production guests cannot sign in until a provider is added.

## Manual equivalent
```
docker compose -p lakshmi-resort-prod -f deploy/docker-compose.yml --env-file C:\ProgramData\LakshmiResort\production.env up -d --build
```
