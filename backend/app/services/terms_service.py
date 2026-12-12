"""Versioned terms, house rules and privacy notice (A5.11, A5.12).

Placeholders written as {{name}} are filled from resort configuration so the
rules always match the system settings. A document with an unfilled or unknown
placeholder cannot be published or shown (A5.12, A16-29b, DB-064).
"""
import re
from datetime import date, datetime, time, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Resort, ResortConfiguration, TermsVersion
from app.services.audit import write_audit
from app.services.config_service import effective_config

DOCUMENT_TYPES = ("TERMS", "HOUSE_RULES", "PRIVACY_NOTICE", "CORPORATE_TERMS")   # CR-8: corporate package terms
PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")

ALCOHOL_TEXT = {
    "PRIVATE_ROOMS_ONLY": "permitted only inside private rooms",
    "NOT_PERMITTED": "not permitted on resort premises",
}
CORPORATE_ALCOHOL_TEXT = {
    "OUTSIDE_ALLOWED": "guests may bring their own (outside) alcohol.",
    "NOT_PERMITTED": "no alcohol is allowed on the premises during the outing.",
}
PET_TEXT = {
    "NOT_PERMITTED": "Pets are not permitted on the resort premises.",
    "PET_FRIENDLY_ROOMS": ("Pets are welcome in designated pet-friendly rooms only. Pets must be kept "
                           "on a leash in public areas and never left unattended."),
}


def fmt_time(t: time | None) -> str | None:
    if t is None:
        return None
    return t.strftime("%I:%M %p").lstrip("0")


def fmt_inr(amount: Decimal | None) -> str | None:
    """Indian digit grouping, e.g. 125000 -> ₹1,25,000."""
    if amount is None:
        return None
    q = Decimal(amount).quantize(Decimal("0.01"))
    whole, frac = f"{q:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    text = ",".join(groups + [tail]) if groups else tail
    return f"₹{text}" + ("" if frac == "00" else f".{frac}")


def placeholder_values(resort: Resort, cfg: ResortConfiguration) -> dict[str, str | None]:
    return {
        "resort_name": resort.name or None,
        "check_in_time": fmt_time(cfg.check_in_time),
        "check_out_time": fmt_time(cfg.check_out_time),
        "visitor_hours_start": fmt_time(cfg.visitor_hours_start),
        "visitor_hours_end": fmt_time(cfg.visitor_hours_end),
        "quiet_hours_start": fmt_time(cfg.quiet_hours_start),
        "quiet_hours_end": fmt_time(cfg.quiet_hours_end),
        "pool_hours_start": fmt_time(cfg.pool_hours_start),
        "pool_hours_end": fmt_time(cfg.pool_hours_end),
        "child_supervision_age": (str(cfg.pool_child_supervision_age)
                                  if cfg.pool_child_supervision_age is not None else None),
        "smoking_cleaning_fee": fmt_inr(cfg.smoking_cleaning_fee),
        "outside_alcohol_rule": ALCOHOL_TEXT.get(cfg.outside_alcohol_policy or ""),
        "pet_rule": PET_TEXT.get(cfg.pet_policy or ""),
        "corporate_rate_per_person": fmt_inr(cfg.corporate_rate_per_person),
        "corporate_min_persons": str(cfg.corporate_min_persons) if cfg.corporate_min_persons else None,
        "corporate_max_persons": str(cfg.corporate_max_persons) if cfg.corporate_max_persons else None,
        "corporate_check_in_time": fmt_time(cfg.corporate_check_in_time),
        "corporate_check_out_time": fmt_time(cfg.corporate_check_out_time),
        "corporate_alcohol_rule": CORPORATE_ALCOHOL_TEXT.get(cfg.corporate_alcohol_policy or ""),
    }


def render(template: str, values: dict[str, str | None]) -> dict:
    used = list(dict.fromkeys(PLACEHOLDER_RE.findall(template)))
    unknown = [p for p in used if p not in values]
    missing = [p for p in used if p in values and not values[p]]
    text = PLACEHOLDER_RE.sub(lambda m: values.get(m.group(1)) or m.group(0), template)
    return {"rendered": text, "placeholders": used, "missing": missing, "unknown": unknown,
            "publishable": not missing and not unknown}


def render_for(db: Session, resort: Resort, template: str, on: date | None = None) -> dict:
    return render(template, placeholder_values(resort, effective_config(db, resort.id, on)))


def list_versions(db: Session, resort_id: int, document_type: str | None = None) -> list[TermsVersion]:
    q = select(TermsVersion).where(TermsVersion.resort_id == resort_id)
    if document_type:
        q = q.where(TermsVersion.document_type == document_type)
    return list(db.scalars(q.order_by(TermsVersion.document_type, TermsVersion.effective_from.desc())))


def current_version(db: Session, resort_id: int, document_type: str) -> TermsVersion:
    v = db.scalar(select(TermsVersion).where(
        TermsVersion.resort_id == resort_id,
        TermsVersion.document_type == document_type,
        TermsVersion.effective_from <= datetime.now(timezone.utc),
    ).order_by(TermsVersion.effective_from.desc()).limit(1))
    if v is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No {document_type} version is in effect")
    return v


def publish_version(db: Session, resort: Resort, *, document_type: str, version_label: str, content: str,
                    effective_from: datetime, actor_id: int) -> TermsVersion:
    if document_type not in DOCUMENT_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown document type")
    check = render_for(db, resort, content, effective_from.date())
    if not check["publishable"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {
            "message": "Cannot publish: every placeholder must have a configured value",
            "missing": check["missing"], "unknown": check["unknown"]})
    exists = db.scalar(select(TermsVersion.id).where(
        TermsVersion.resort_id == resort.id, TermsVersion.document_type == document_type,
        TermsVersion.version_label == version_label))
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Version '{version_label}' already exists")
    v = TermsVersion(resort_id=resort.id, document_type=document_type, version_label=version_label,
                     content=content, effective_from=effective_from, created_by_user_id=actor_id,
                     created_at=datetime.now(timezone.utc))
    db.add(v)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor_id, entity_name="terms_versions",
                entity_id=v.id, action="PUBLISH", before=None,
                after={"document_type": document_type, "version_label": version_label,
                       "effective_from": effective_from, "content_length": len(content)})
    return v
