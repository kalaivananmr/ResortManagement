"""Data protection (A20, DPDP Act 2023) with decision D-38 (29 Nov 2026): personal data is kept for a period the
administrator sets in years and months (for example 1 year 5 months) after the customer's last stay or contact,
then anonymised. Financial records (bookings, payments, invoices and credit notes) are kept as accounting law
requires: their amounts and references stay; the person they belong to no longer can be identified from the
customer record, guests, conversations or messages.

Customers can see their data (immediate download), ask for corrections or deletion, and withdraw consent; every
request and how it was handled is recorded in data_subject_requests (A20).
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.services import messaging
from app.services.audit import write_audit
from app.services.config_service import effective_config, resort_today

ACTIVE = ("PENDING_PAYMENT", "CONFIRMED", "CHECKED_IN")
RESPONSE_DAYS = 30           # target for answering a request (shown to the customer and on the staff list)
ANON_NAME = "Anonymised guest"


def now() -> datetime:
    return datetime.now(timezone.utc)


def months_before(d: date, years: int, months: int) -> date:
    total = d.year * 12 + (d.month - 1) - (years * 12 + months)
    y, m = divmod(total, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


# ---------------------------------------------------------------- what is held about a customer

def export(db: Session, customer_id: int) -> dict:
    one = lambda q, **p: [dict(r._mapping) for r in db.execute(text(q), {"c": customer_id, **p})]  # noqa: E731
    cust = one("SELECT id, full_name, mobile_e164 AS mobile, email, created_at, mobile_verified_at, anonymised_at "
               "FROM resort_app.customers WHERE id = :c")
    if not cust:
        raise HTTPException(404, "Customer not found")
    return {
        "generated_at": now(), "customer": cust[0],
        "consents": one("SELECT consent_type, granted, channel::text, notice_version, recorded_at FROM "
                        "resort_app.customer_consents WHERE customer_id = :c ORDER BY id"),
        "bookings": one("SELECT b.booking_reference, b.status::text, b.check_in, (CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in ELSE b.check_out END) AS check_out, b.guest_count, "
                        "b.total_amount, b.amount_paid, b.amount_refunded, b.booking_channel::text AS channel, b.created_at, "
                        "(SELECT json_agg(json_build_object('name', g.guest_name, 'type', g.guest_type, 'age', g.age_years, "
                        "'id_type', g.id_document_type)) FROM resort_app.booking_guests g WHERE g.booking_id = b.id) AS guests "
                        "FROM resort_app.bookings b WHERE b.customer_id = :c ORDER BY b.id"),
        "enquiries": one("SELECT id, channel::text, enquiry_status, requested_check_in, requested_check_out, remarks, "
                         "food_requirements, created_at FROM resort_app.enquiries WHERE customer_id = :c ORDER BY id"),
        "whatsapp_messages": one("SELECT m.direction, m.sender, m.message_text, m.received_at FROM resort_app.whatsapp_messages m "
                                 "JOIN resort_app.whatsapp_conversations w ON w.id = m.conversation_id "
                                 "WHERE w.customer_id = :c ORDER BY m.id"),
        "requests": one("SELECT id, request_type, status, details, resolution_notes, received_at, closed_at "
                        "FROM resort_app.data_subject_requests WHERE customer_id = :c ORDER BY id"),
        "note": "Payments, invoices and credit notes are kept as accounting law requires and are available on request.",
    }


def has_open_business(db: Session, customer_id: int) -> str | None:
    r = db.execute(text("SELECT count(*) FILTER (WHERE status::text = ANY(:a)) AS active, "
                        "count(*) FILTER (WHERE amount_due > 0 AND status::text NOT IN ('CANCELLED', 'EXPIRED')) AS due "
                        "FROM resort_app.bookings WHERE customer_id = :c"), {"a": list(ACTIVE), "c": customer_id}).first()
    if r.active:
        return "the customer has a booking that is not finished yet"
    if r.due:
        return "the customer has an unpaid bill"
    return None


def anonymise(db: Session, customer_id: int) -> None:
    """Remove what identifies the person; keep amounts, dates and references (accounting records)."""
    old = db.execute(text("SELECT mobile_e164 FROM resort_app.customers WHERE id = :c AND anonymised_at IS NULL"),
                     {"c": customer_id}).scalar()
    if old is None:
        return
    p = {"c": customer_id, "anon": f"ANON-{customer_id}", "old": old}
    for q in (
        "UPDATE resort_app.customers SET full_name = 'Anonymised guest', mobile_e164 = :anon, email = NULL, "
        "mobile_verified_at = NULL, anonymised_at = now(), updated_at = now() WHERE id = :c",
        "UPDATE resort_app.booking_guests SET guest_name = NULL, id_document_number = NULL "
        "WHERE booking_id IN (SELECT id FROM resort_app.bookings WHERE customer_id = :c)",
        "UPDATE resort_app.guest_id_documents SET encrypted_content = NULL, purged_at = now() WHERE purged_at IS NULL AND "
        "booking_guest_id IN (SELECT g.id FROM resort_app.booking_guests g JOIN resort_app.bookings b ON b.id = g.booking_id "
        "WHERE b.customer_id = :c)",
        "UPDATE resort_app.booking_food_selections SET special_instructions = NULL "
        "WHERE booking_id IN (SELECT id FROM resort_app.bookings WHERE customer_id = :c)",
        "UPDATE resort_app.whatsapp_messages SET message_text = '[removed]' WHERE conversation_id IN "
        "(SELECT id FROM resort_app.whatsapp_conversations WHERE customer_id = :c)",
        "UPDATE resort_app.whatsapp_conversations SET wa_contact_e164 = :anon, bot_context = '{}'::jsonb, state = 'CLOSED', "
        "closed_at = COALESCE(closed_at, now()) WHERE customer_id = :c",
        "UPDATE resort_app.enquiries SET enquiry_notes = NULL, remarks = NULL, food_requirements = NULL WHERE customer_id = :c",
        "UPDATE resort_app.notifications SET payload = jsonb_build_object('removed', true) WHERE customer_id = :c",
        "UPDATE resort_app.otp_challenges SET mobile_e164 = :anon WHERE mobile_e164 = :old",
        "UPDATE resort_app.data_subject_requests SET details = NULL WHERE customer_id = :c",
    ):
        db.execute(text(q), p)


# ---------------------------------------------------------------- requests (A20)

class RequestIn(BaseModel):
    request_type: str = Field(pattern="^(CORRECTION|DELETION)$")
    details: str | None = Field(default=None, max_length=1000)


def create_request(db: Session, customer_id: int, kind: str, details: str | None, channel: str,
                   recorded_by: int | None = None, status: str = "OPEN", notes: str | None = None) -> dict:
    if kind == "CORRECTION" and not (details or "").strip():
        raise HTTPException(422, "Say what should be corrected")
    if status == "OPEN" and db.execute(text("SELECT 1 FROM resort_app.data_subject_requests WHERE customer_id = :c "
                                            "AND request_type = :k AND status = 'OPEN'"), {"c": customer_id, "k": kind}).first():
        raise HTTPException(409, "A request of this kind is already open")
    rid = db.execute(text(
        "INSERT INTO resort_app.data_subject_requests (customer_id, request_type, status, details, channel, due_at, "
        "recorded_by_user_id, resolution_notes, closed_at, handled_by_user_id) VALUES (:c, :k, CAST(:s AS varchar), :d, "
        "CAST(:ch AS resort_app.enquiry_channel), :due, :u, :n, "
        "CASE WHEN CAST(:s AS varchar) = 'OPEN' THEN NULL ELSE now() END, CAST(:u AS bigint)) "
        "RETURNING id"),
        {"c": customer_id, "k": kind, "s": status, "d": details, "ch": channel, "u": recorded_by, "n": notes,
         "due": now() + timedelta(days=RESPONSE_DAYS)}).scalar()
    return get_request(db, rid)


def get_request(db: Session, rid: int) -> dict:
    r = db.execute(text(SELECT + " WHERE r.id = :i"), {"i": rid}).first()
    if r is None:
        raise HTTPException(404, "Request not found")
    return dict(r._mapping)


SELECT = """
    SELECT r.id, r.request_type, r.status, r.details, r.resolution_notes, r.channel::text AS channel, r.received_at,
           r.due_at, r.closed_at, r.customer_id, c.full_name AS customer, c.mobile_e164 AS mobile, c.email,
           u.display_name AS handled_by, c.anonymised_at
      FROM resort_app.data_subject_requests r JOIN resort_app.customers c ON c.id = r.customer_id
      LEFT JOIN resort_app.users u ON u.id = r.handled_by_user_id"""


def list_requests(db: Session, resort: Resort, status: str | None) -> list[dict]:
    q = SELECT + " WHERE c.resort_id = :r" + (" AND r.status = :s" if status else "") + \
        " ORDER BY (r.status = 'OPEN') DESC, r.received_at"
    return [dict(x._mapping) for x in db.execute(text(q), {"r": resort.id, "s": status})]


class DecisionIn(BaseModel):
    approve: bool
    notes: str = Field(min_length=3, max_length=1000)
    full_name: str | None = Field(default=None, min_length=2, max_length=160)     # CORRECTION
    email: str | None = Field(default=None, max_length=254)


def decide(db: Session, resort: Resort, rid: int, body: DecisionIn, actor: int) -> dict:
    r = db.execute(text("SELECT * FROM resort_app.data_subject_requests WHERE id = :i FOR UPDATE"), {"i": rid}).first()
    if r is None:
        raise HTTPException(404, "Request not found")
    if r.status != "OPEN":
        raise HTTPException(409, "This request has already been handled")
    status = "REJECTED"
    if body.approve:
        status = "COMPLETED"
        if r.request_type == "DELETION":
            why = has_open_business(db, r.customer_id)
            if why:
                raise HTTPException(409, f"Deletion cannot be completed yet: {why}. Reject it with this reason, or "
                                         f"complete it after the stay is finished and paid.")
            anonymise(db, r.customer_id)                                         # DB-037
        elif r.request_type == "CORRECTION":
            if not body.full_name and not body.email:
                raise HTTPException(422, "Enter the corrected name or email")
            before = db.execute(text("SELECT full_name, email FROM resort_app.customers WHERE id = :c"),
                                {"c": r.customer_id}).first()
            db.execute(text("UPDATE resort_app.customers SET full_name = COALESCE(:n, full_name), "
                            "email = COALESCE(:e, email), updated_at = now() WHERE id = :c"),
                       {"n": body.full_name, "e": body.email, "c": r.customer_id})
            write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="customers", entity_id=r.customer_id,
                        action="CORRECTED", before=dict(before._mapping),
                        after={"full_name": body.full_name, "email": body.email})
    db.execute(text("UPDATE resort_app.data_subject_requests SET status = :s, resolution_notes = :n, "
                    "handled_by_user_id = :u, closed_at = now() WHERE id = :i"),
               {"s": status, "n": body.notes, "u": actor, "i": rid})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="data_subject_requests", entity_id=rid,
                action=status, before={"status": "OPEN", "type": r.request_type}, after={"status": status, "notes": body.notes})
    return get_request(db, rid)


def set_consents(db: Session, customer_id: int, whatsapp: bool | None, marketing: bool | None, channel: str) -> dict:
    """Customers change their WhatsApp and marketing consent themselves; marketing is separate from booking (A20)."""
    if whatsapp is not None and whatsapp != messaging.has_whatsapp_consent(db, customer_id):
        messaging.record_consent(db, customer_id, whatsapp, channel)
        if not whatsapp:
            create_request(db, customer_id, "WITHDRAW_CONSENT", "WhatsApp updates", channel, status="COMPLETED",
                           notes="Withdrawn by the customer; recorded at once")
    if marketing is not None and marketing != has_marketing(db, customer_id):
        db.execute(text("INSERT INTO resort_app.customer_consents (customer_id, consent_type, granted, channel) "
                        "VALUES (:c, 'MARKETING', :g, CAST(:ch AS resort_app.enquiry_channel))"),
                   {"c": customer_id, "g": marketing, "ch": channel})
        if not marketing:
            create_request(db, customer_id, "WITHDRAW_CONSENT", "Marketing messages", channel, status="COMPLETED",
                           notes="Withdrawn by the customer; recorded at once")
    return consents(db, customer_id)


def has_marketing(db: Session, customer_id: int) -> bool:
    return bool(db.execute(text("SELECT granted FROM resort_app.customer_consents WHERE customer_id = :c AND "
                                "consent_type = 'MARKETING' ORDER BY id DESC LIMIT 1"), {"c": customer_id}).scalar())


def consents(db: Session, customer_id: int) -> dict:
    return {"whatsapp": messaging.has_whatsapp_consent(db, customer_id), "marketing": has_marketing(db, customer_id)}


# ---------------------------------------------------------------- D-38 retention

def retention_status(db: Session, resort: Resort, today: date | None = None) -> dict:
    cfg = effective_config(db, resort.id)
    today = today or resort_today(db, resort.id)
    y, m = cfg.personal_data_retention_years, cfg.personal_data_retention_months
    out = {"years": y, "months": m, "cutoff": None, "due": 0,
           "runs": [dict(r._mapping) for r in db.execute(text(
               "SELECT cutoff_date, customers_anonymised, ran_at FROM resort_app.retention_runs WHERE resort_id = :r "
               "ORDER BY id DESC LIMIT 10"), {"r": resort.id})]}
    if y is None:
        return out
    out["cutoff"] = months_before(today, y, m)
    out["due"] = len(_due(db, resort, out["cutoff"]))
    return out


def _due(db: Session, resort: Resort, cutoff: date) -> list[int]:
    """Customers whose last stay or contact ended before the cutoff, with nothing open or unpaid."""
    return list(db.execute(text("""
        SELECT c.id FROM resort_app.customers c
         WHERE c.resort_id = :r AND c.anonymised_at IS NULL
           AND GREATEST(c.created_at::date,
                 COALESCE((SELECT max(b.check_out) FROM resort_app.bookings b WHERE b.customer_id = c.id), DATE '2000-01-01'),
                 COALESCE((SELECT max(b.updated_at)::date FROM resort_app.bookings b WHERE b.customer_id = c.id), DATE '2000-01-01'),
                 COALESCE((SELECT max(e.updated_at)::date FROM resort_app.enquiries e WHERE e.customer_id = c.id), DATE '2000-01-01'),
                 COALESCE((SELECT max(w.last_inbound_at)::date FROM resort_app.whatsapp_conversations w
                            WHERE w.customer_id = c.id), DATE '2000-01-01')) < :cut
           AND NOT EXISTS (SELECT 1 FROM resort_app.bookings b WHERE b.customer_id = c.id
                            AND (b.status::text = ANY(:a) OR (b.amount_due > 0 AND b.status::text NOT IN ('CANCELLED', 'EXPIRED'))))
         ORDER BY c.id"""), {"r": resort.id, "cut": cutoff, "a": list(ACTIVE)}).scalars())


def run_retention(db: Session, resort: Resort, today: date | None = None, actor: int | None = None) -> dict:
    cfg = effective_config(db, resort.id)
    if cfg.personal_data_retention_years is None:
        return {"ran": False, "reason": "Retention period not set (D-38)"}
    today = today or resort_today(db, resort.id)
    cutoff = months_before(today, cfg.personal_data_retention_years, cfg.personal_data_retention_months)
    ids = _due(db, resort, cutoff)
    for cid in ids:
        anonymise(db, cid)
    db.execute(text("INSERT INTO resort_app.retention_runs (resort_id, cutoff_date, customers_anonymised) "
                    "VALUES (:r, :c, :n)"), {"r": resort.id, "c": cutoff, "n": len(ids)})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="retention_runs", entity_id=str(cutoff),
                action="RETENTION_RUN", before=None, after={"cutoff": cutoff, "anonymised": len(ids)})
    return {"ran": True, "cutoff": cutoff, "anonymised": len(ids)}


def daily_retention(db: Session, resort: Resort) -> None:
    """No longer scheduled (CR-10, 8 Dec 2026: guest records are kept). Kept for a deliberate run only."""
    if not db.execute(text("SELECT pg_try_advisory_xact_lock(80038)")).scalar():
        return
    if not db.execute(text("SELECT 1 FROM resort_app.retention_runs WHERE resort_id = :r AND ran_at::date = current_date"),
                      {"r": resort.id}).first():
        run_retention(db, resort)
