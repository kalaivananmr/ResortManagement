"""Audit trail (A13: who changed a value, when, previous and new values; A14 rule 14)."""
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from app.models import AuditLog

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def to_jsonable(obj: Any) -> Any:
    return jsonable_encoder(obj)


def write_audit(
    db: Session,
    *,
    resort_id: int,
    actor_user_id: int | None,
    entity_name: str,
    entity_id: str | int,
    action: str,
    before: dict | None,
    after: dict | None,
) -> AuditLog:
    entry = AuditLog(
        resort_id=resort_id,
        actor_user_id=actor_user_id,
        entity_name=entity_name,
        entity_id=str(entity_id),
        action=action,
        before_data=to_jsonable(before) if before is not None else None,
        after_data=to_jsonable(after) if after is not None else None,
        correlation_id=correlation_id_var.get(),
        created_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.flush()
    return entry


def changed_only(before: dict, after: dict) -> tuple[dict, dict]:
    """Reduce two snapshots to the keys whose values differ."""
    keys = [k for k in after if to_jsonable(before.get(k)) != to_jsonable(after.get(k))]
    return {k: before.get(k) for k in keys}, {k: after.get(k) for k in keys}
