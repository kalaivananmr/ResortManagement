"""System health and alerts (A19, B11.1) with decision D-37 (data loss and recovery time at most 30 minutes).

Each check returns ok / alert with the measured value, so the administrator sees at a glance what needs attention:
hold-expiry lag, outbox backlog and failures, rejected webhook signatures, payments needing review, open
reconciliation items, failed refunds, connection-pool use, server errors, WAL archiving (RPO), base backups and
the last restore test (RTO), retention, and whether payments and WhatsApp run live or in simulator mode.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings

RPO_MINUTES = 30            # D-37
RTO_MINUTES = 30            # D-37
_errors: deque[float] = deque(maxlen=10000)
_lock = threading.Lock()


def note_server_error() -> None:
    with _lock:
        _errors.append(time.time())


def errors_last_hour() -> int:
    cut = time.time() - 3600
    with _lock:
        return sum(1 for t in _errors if t >= cut)


def record_security_event(event_type: str, source: str, details: dict) -> None:
    """Written in its own transaction, so it is kept even though the request itself is refused."""
    import json
    from app.db import SessionLocal
    with SessionLocal() as db:
        db.execute(text("INSERT INTO resort_app.security_events (event_type, source, details) "
                        "VALUES (:t, :s, CAST(:d AS jsonb))"), {"t": event_type, "s": source, "d": json.dumps(details)})
        db.commit()


def _age_minutes(ts) -> float | None:
    if ts is None:
        return None
    return round((datetime.now(timezone.utc) - ts).total_seconds() / 60, 1)


def checks(db: Session) -> dict:
    from app.db import engine
    q = lambda sql, **p: db.execute(text(sql), p).scalar()  # noqa: E731
    out: list[dict] = []

    def add(name: str, ok: bool, value, detail: str):
        out.append({"check": name, "ok": bool(ok), "value": value, "detail": detail})

    lag = q("SELECT count(*) FROM resort_app.inventory_allocations WHERE status = 'HELD' "
            "AND hold_expires_at < now() - interval '2 minutes'")
    add("Hold expiry job", lag == 0, lag, "Holds more than 2 minutes past expiry still held (alert above 0)")
    backlog = q("SELECT count(*) FROM resort_app.notifications WHERE status = 'PENDING' "
                "AND next_attempt_at < now() - interval '5 minutes'")
    add("Message outbox backlog", backlog == 0, backlog, "Messages due more than 5 minutes ago and not sent")
    failed = q("SELECT count(*) FROM resort_app.notifications WHERE status = 'FAILED' AND created_at > now() - interval '24 hours'")
    add("Messages failed (24 h)", failed == 0, failed, "Messages that could not be sent after all retries")
    sig = q("SELECT count(*) FROM resort_app.security_events WHERE event_type = 'WEBHOOK_SIGNATURE_REJECTED' "
            "AND created_at > now() - interval '24 hours'")
    add("Webhook signatures rejected (24 h)", sig == 0, sig, "Payment or WhatsApp webhooks with a bad signature (DB-026)")
    review = q("SELECT count(*) FROM resort_app.payments WHERE status = 'NEEDS_REVIEW'")
    add("Payments needing review", review == 0, review, "Payments with an amount or status problem")
    recon = q("SELECT count(*) FROM resort_app.payment_reconciliation_items WHERE status = 'OPEN'")
    add("Open reconciliation items", recon == 0, recon, "Differences between the gateway and the system")
    refunds = q("SELECT count(*) FROM resort_app.refunds WHERE status = 'FAILED'")
    add("Failed refunds", refunds == 0, refunds, "Refunds the gateway could not pay")
    pool = engine.pool
    used, size = pool.checkedout(), pool.size() + getattr(pool, "_max_overflow", 0)
    add("Database connections", used < size * 0.8, f"{used} of {size}", "Connections in use (alert at 80 %)")
    errs = errors_last_hour()
    add("Server errors (1 h)", errs < 10, errs, "Responses with status 500 or above (alert at 10 an hour)")

    arch = db.execute(text("SELECT last_archived_time, failed_count, last_failed_time FROM pg_stat_archiver")).first()
    archiving = q("SELECT setting FROM pg_settings WHERE name = 'archive_mode'")
    age = _age_minutes(arch.last_archived_time) if arch else None
    add("WAL archiving (RPO)", archiving == "on" and age is not None and age <= RPO_MINUTES,
        "off" if archiving != "on" else (f"{age} min ago" if age is not None else "nothing archived yet"),
        f"Last write-ahead log segment archived; must be within {RPO_MINUTES} minutes (D-37)")
    base = db.execute(text("SELECT finished_at, succeeded FROM resort_app.backup_runs WHERE kind = 'BASE_BACKUP' "
                           "ORDER BY id DESC LIMIT 1")).first()
    b_age = _age_minutes(base.finished_at) if base else None
    add("Base backup", bool(base and base.succeeded and b_age <= 26 * 60),
        f"{round(b_age / 60, 1)} h ago" if b_age is not None else "none", "Daily base backup (alert after 26 hours)")
    rt = db.execute(text("SELECT finished_at, succeeded, details FROM resort_app.backup_runs WHERE kind = 'RESTORE_TEST' "
                         "ORDER BY id DESC LIMIT 1")).first()
    rt_ok = bool(rt and rt.succeeded and _age_minutes(rt.finished_at) <= 92 * 24 * 60
                 and float(rt.details.get("restore_minutes", 999)) <= RTO_MINUTES)
    add("Restore test (RTO)", rt_ok,
        f"{rt.details.get('restore_minutes')} min, {rt.finished_at:%d %b %Y}" if rt else "never",
        f"A full restore tested at least every quarter, within {RTO_MINUTES} minutes (D-37)")
    last_ret = q("SELECT max(ran_at) FROM resort_app.retention_runs")
    r_age = _age_minutes(last_ret)
    add("Personal-data retention job", r_age is not None and r_age <= 26 * 60,
        f"{round(r_age / 60, 1)} h ago" if r_age is not None else "never", "Daily anonymisation run (D-38)")
    add("Payment gateway", settings.payment_gateway != "simulator", settings.payment_gateway,
        "Simulator until the live Razorpay keys are set")
    add("WhatsApp", settings.whatsapp_provider == "meta", settings.whatsapp_provider,
        "Simulator until the resort's Meta account is connected")
    return {"checked_at": datetime.now(timezone.utc), "alerts": sum(1 for c in out if not c["ok"]), "checks": out,
            "backups": [dict(r._mapping) for r in db.execute(text(
                "SELECT kind, started_at, finished_at, succeeded, details FROM resort_app.backup_runs ORDER BY id DESC LIMIT 10"))],
            "security_events": [dict(r._mapping) for r in db.execute(text(
                "SELECT event_type, source, details, created_at FROM resort_app.security_events ORDER BY id DESC LIMIT 10"))]}
