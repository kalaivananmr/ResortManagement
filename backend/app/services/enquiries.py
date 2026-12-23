"""Staff enquiry screen (A11, B8.11 /staff/enquiries). An enquiry records who asked, for which dates and
guests, the availability result and the price quoted by the central engines (never a hand-made price),
its status, follow-up date, remarks and the staff member it is assigned to. A converted enquiry is
linked to the booking made from it."""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.services import holds, inventory
from app.services.audit import write_audit
from app.services.otp import normalise_mobile
from app.services.pricing import StayRequest, build_quote

STATUSES = ("OPEN", "QUOTED", "FOLLOW_UP", "CONVERTED", "LOST", "CLOSED")


class EnquiryIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    mobile: str = Field(min_length=8, max_length=20)
    channel: str = Field(default="VOICE", pattern="^(VOICE|WHATSAPP|WALK_IN|WEB)$")
    check_in: date | None = None
    check_out: date | None = None
    adults: int | None = Field(default=None, ge=0, le=100)
    child_ages: list[int] = Field(default_factory=list, max_length=50)
    room_ids: list[int] = Field(default_factory=list)
    whole_resort: bool = False
    package: str | None = Field(default=None, pattern="^CORPORATE$")   # 14 Dec 2026: corporate day outing
    food_requirements: str | None = Field(default=None, max_length=1000)
    follow_up_at: datetime | None = None
    remarks: str | None = Field(default=None, max_length=2000)
    assigned_user_id: int | None = None


class EnquiryPatch(BaseModel):
    status: str | None = Field(default=None, pattern="^(OPEN|QUOTED|FOLLOW_UP|CONVERTED|LOST|CLOSED)$")
    follow_up_at: datetime | None = None
    remarks: str | None = Field(default=None, max_length=2000)
    assigned_user_id: int | None = None


def _quote(db: Session, resort: Resort, body: EnquiryIn) -> tuple[str, Decimal | None]:
    if body.package == "CORPORATE" and body.check_in and not body.check_out:
        body.check_out = date.fromordinal(body.check_in.toordinal() + 1)     # a day outing: the day is blocked
    if not (body.check_in and body.check_out and body.adults and (body.room_ids or body.whole_resort or body.package)):
        return "Dates, guests and rooms needed for a quote", None
    corp = body.package == "CORPORATE"
    req = StayRequest(check_in=body.check_in, check_out=body.check_out, adults=body.adults,
                      child_ages=[] if corp else body.child_ages, room_ids=[] if corp else body.room_ids,
                      whole_resort=body.whole_resort or corp, package=body.package)
    try:
        q = build_quote(db, resort, req)
    except HTTPException as e:
        d = e.detail
        return (d.get("message") if isinstance(d, dict) else str(d))[:200], None
    taken = inventory.conflicts(db, resort.id, [r["id"] for r in q["rooms"]], body.check_in, body.check_out)
    if taken:
        return "Not available for these dates", q["total"]
    if corp:
        return f"Available: corporate day outing on {body.check_in:%d %b %Y}, {body.adults} persons", q["total"]
    return f"Available: {', '.join(r['name'] for r in q['rooms'])}, {q['nights']} night(s)", q["total"]


def create(db: Session, resort: Resort, body: EnquiryIn, actor: int) -> dict:
    mobile = normalise_mobile(body.mobile)
    cust = holds.find_or_create_customer(db, resort, mobile, body.full_name.strip(), None,
                                         verified=body.channel == "WHATSAPP")
    result, total = _quote(db, resort, body)
    status = "QUOTED" if total is not None and result.startswith("Available") else "OPEN"
    eid = db.execute(text("""
        INSERT INTO resort_app.enquiries (resort_id, customer_id, channel, requested_check_in, requested_check_out,
            guest_count, enquiry_status, enquiry_notes, assigned_user_id, adults, child_ages, room_ids, whole_resort,
            food_requirements, availability_result, quoted_total, quoted_at, follow_up_at, remarks, package)
        VALUES (:r, :c, CAST(:ch AS resort_app.enquiry_channel), :ci, :co, :g, :s, NULL, :u, :a, CAST(:ages AS jsonb),
            CAST(:rooms AS jsonb), :w, :f, :res, CAST(:t AS numeric), CASE WHEN CAST(:t AS numeric) IS NULL THEN NULL ELSE now() END, :fu, :rm, :pk)
        RETURNING id"""), {"r": resort.id, "c": cust.id, "ch": body.channel, "ci": body.check_in, "co": body.check_out,
                           "g": (body.adults or 0) + len(body.child_ages) or None, "s": status,
                           "u": body.assigned_user_id or actor, "a": body.adults, "ages": json.dumps(body.child_ages),
                           "rooms": json.dumps(body.room_ids), "w": body.whole_resort or body.package == "CORPORATE", "f": body.food_requirements,
                           "res": result, "t": total, "fu": body.follow_up_at, "rm": body.remarks,
                           "pk": body.package}).scalar()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="enquiries", entity_id=eid, action="CREATE",
                before=None, after={"status": status, "quoted_total": total, "availability": result})
    return get(db, eid)


def update(db: Session, resort: Resort, eid: int, body: EnquiryPatch, actor: int) -> dict:
    before = get(db, eid)
    sets = {k: v for k, v in body.model_dump(exclude_unset=True).items()}
    cols = {"status": "enquiry_status", "follow_up_at": "follow_up_at", "remarks": "remarks",
            "assigned_user_id": "assigned_user_id"}
    if sets:
        db.execute(text("UPDATE resort_app.enquiries SET " + ", ".join(f"{cols[k]} = :{k}" for k in sets)
                        + ", updated_at = now() WHERE id = :id"), {**sets, "id": eid})
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="enquiries", entity_id=eid, action="UPDATE",
                before={k: before.get(k) for k in sets}, after=sets)
    return get(db, eid)


def link_booking(db: Session, eid: int, booking_id: int) -> None:
    db.execute(text("UPDATE resort_app.bookings SET enquiry_id = :e WHERE id = :b"), {"e": eid, "b": booking_id})
    db.execute(text("UPDATE resort_app.enquiries SET enquiry_status = 'CONVERTED', updated_at = now() WHERE id = :e"),
               {"e": eid})


SELECT = """
    SELECT e.id, e.channel::text AS channel, e.enquiry_status AS status, e.requested_check_in AS check_in,
           e.requested_check_out AS check_out, e.adults, e.child_ages, e.room_ids, e.whole_resort, e.package, e.food_requirements,
           e.availability_result, e.quoted_total, e.quoted_at, e.follow_up_at, e.remarks, e.created_at,
           c.full_name, c.mobile_e164 AS mobile, u.display_name AS assigned_to, e.assigned_user_id,
           (SELECT booking_reference FROM resort_app.bookings b WHERE b.enquiry_id = e.id LIMIT 1) AS booking_reference
      FROM resort_app.enquiries e JOIN resort_app.customers c ON c.id = e.customer_id
      LEFT JOIN resort_app.users u ON u.id = e.assigned_user_id
     WHERE e.request_type IS NULL"""


def get(db: Session, eid: int) -> dict:
    row = db.execute(text(SELECT + " AND e.id = :i"), {"i": eid}).first()
    if row is None:
        raise HTTPException(404, "Enquiry not found")
    return dict(row._mapping)


def list_(db: Session, status: str | None) -> list[dict]:
    q = SELECT + (" AND e.enquiry_status = :s" if status else "") + " ORDER BY COALESCE(e.follow_up_at, e.created_at)"
    return [dict(r._mapping) for r in db.execute(text(q), {"s": status})]

