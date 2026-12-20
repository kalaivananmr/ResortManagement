import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from sqlalchemy import text

from app.config import settings
from app.db import SessionLocal, engine
from app.routers import (admin, admin_pricing, booking, changes, common, finance, food_api, operations_api, whatsapp_api,
                         mobile_api, phase8_api,
                         payments_api, staff)
from app.services import health as health_service
from app.services.audit import correlation_id_var
from app.services import messaging, payments
from app.services.inventory import expire_holds

log = logging.getLogger("jobs")


def run_expiry_once() -> int:
    """B8.2 / B8.10 / B8.12: expire holds and their payment links. Idempotent; safe on several workers."""
    with SessionLocal() as db:
        n = len(expire_holds(db))
        payments.expire_links(db)
        db.commit()
        return n


def run_outbox_once() -> int:
    """B8.7: send due notifications."""
    with SessionLocal() as db:
        n = messaging.dispatch(db)
        db.commit()
        return n


def run_payment_poll_once() -> dict:
    """Ask the gateway about open payments (outgoing calls only); confirms bookings paid by UPI, card etc.
    even when the gateway's webhooks cannot reach this server."""
    from app.auth import get_resort
    with SessionLocal() as db:
        out = payments.poll_gateway(db, get_resort(db))
        db.commit()
        if out.get("recorded") or out.get("errors"):
            log.info("payment check: %s", out)
        return out


def run_hourly_once() -> None:
    """B8.10: pending-bill flagging (item 3) and yesterday's reconciliation if not yet run."""
    from datetime import timedelta
    from sqlalchemy import text as sa_text
    from app.auth import get_resort
    from app.services import reconciliation
    from app.services.config_service import resort_today
    with SessionLocal() as db:
        payments.pending_bill_sweep(db)
        from app.services.operations import purge_id_copies
        purge_id_copies(db)                      # D-20 retention
        resort = get_resort(db)
        from app.services import reminders
        reminders.run(db, resort)                # A12.4 reminders (deduplicated)
        # CR-10 (8 Dec 2026): guest records and their mobile sign-in are kept; no automatic anonymisation.
        # A guest's own deletion request is still handled by the administrator (privacy requests).
        day = resort_today(db, resort.id) - timedelta(days=1)
        if not db.execute(sa_text("SELECT 1 FROM resort_app.reconciliation_runs WHERE settlement_date = :d"),
                          {"d": day}).first():
            reconciliation.run(db, resort, day, None)
        db.commit()


async def _loop(job, seconds: int, name: str):
    while True:
        try:
            await run_in_threadpool(job)
        except Exception:  # keep the worker alive; the next run retries
            log.exception("%s run failed", name)
        await asyncio.sleep(seconds)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from app import preflight
    preflight.check()            # production: refuse to start with development secrets or test shortcuts
    tasks = []
    if settings.hold_expiry_interval_seconds > 0:
        tasks = [asyncio.create_task(_loop(run_expiry_once, settings.hold_expiry_interval_seconds, "hold expiry")),
                 asyncio.create_task(_loop(run_outbox_once, settings.outbox_interval_seconds, "outbox")),
                 asyncio.create_task(_loop(run_hourly_once, 3600, "hourly jobs"))]
        if settings.payment_poll_interval_seconds > 0:
            tasks.append(asyncio.create_task(_loop(run_payment_poll_once, settings.payment_poll_interval_seconds,
                                                   "payment check")))
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(
    title="Lakshmi Resort Booking Management API",
    version="1.11.2",
    description="Resort Booking Management System (spec v2.0, Phases 1-8, version 1.1 and the change requests of 4 Dec 2026).",
    lifespan=lifespan,
    # Production: no public API explorer (the endpoints are for the portal, not for browsing).
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Correlation-Id"],
)


@app.middleware("http")
async def correlation_id(request: Request, call_next):
    cid = request.headers.get("X-Correlation-Id") or uuid.uuid4().hex
    token = correlation_id_var.set(cid)
    try:
        response = await call_next(request)
    except Exception:
        health_service.note_server_error()
        raise
    finally:
        correlation_id_var.reset(token)
    if response.status_code >= 500:
        health_service.note_server_error()
    response.headers["X-Correlation-Id"] = cid
    # A19: protection against common web attacks (the API serves JSON; the test checkout page needs no framing)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/api/health", tags=["ops"])
def health():
    with engine.connect() as c:
        role = c.execute(text("select current_user")).scalar()
        version = c.execute(text("select version_num from public.alembic_version")).scalar()
    return {"status": "ok", "db_role": role, "schema_version": version}


app.include_router(common.router)
app.include_router(booking.router)
app.include_router(staff.router)
app.include_router(finance.admin)     # before admin.router: /configuration/{config_id} would catch it
app.include_router(admin.router)
app.include_router(admin_pricing.router)
app.include_router(payments_api.router)
if settings.simulators_allowed:   # test and pilot installations only
    app.include_router(payments_api.sim)
app.include_router(finance.router)
app.include_router(changes.staff)
app.include_router(changes.admin)
app.include_router(changes.guest)
app.include_router(operations_api.router)
app.include_router(operations_api.reports_router)
app.include_router(food_api.public)
app.include_router(food_api.staff)
app.include_router(food_api.admin)
app.include_router(whatsapp_api.public)
app.include_router(whatsapp_api.staff)
app.include_router(whatsapp_api.admin)
if settings.simulators_allowed:
    app.include_router(whatsapp_api.sim)
app.include_router(phase8_api.my)
app.include_router(phase8_api.admin)
app.include_router(phase8_api.staff)
app.include_router(mobile_api.staff)
app.include_router(mobile_api.admin)
