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
from app.routers import admin, admin_pricing, booking, common, staff
from app.services.audit import correlation_id_var
from app.services.inventory import expire_holds

log = logging.getLogger("jobs")


def run_expiry_once() -> int:
    """B8.2 / B8.10: idempotent; safe on several workers."""
    with SessionLocal() as db:
        n = len(expire_holds(db))
        db.commit()
        return n


async def _expiry_loop():
    while True:
        try:
            n = await run_in_threadpool(run_expiry_once)
            if n:
                log.info("Expired %s hold(s)", n)
        except Exception:  # keep the worker alive; next run retries
            log.exception("Hold expiry run failed")
        await asyncio.sleep(settings.hold_expiry_interval_seconds)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_expiry_loop()) if settings.hold_expiry_interval_seconds > 0 else None
    yield
    if task:
        task.cancel()


app = FastAPI(
    title="Lakshmi Resort Booking Management API",
    version="0.2.0-phase2",
    description="Phases 1-2 (Foundation, Booking engine) of the Resort Booking Management System, spec v2.0.",
    lifespan=lifespan,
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
    finally:
        correlation_id_var.reset(token)
    response.headers["X-Correlation-Id"] = cid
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
app.include_router(admin.router)
app.include_router(admin_pricing.router)
