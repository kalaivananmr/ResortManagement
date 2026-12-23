"""Room inventory: availability, hold expiry and date blocks (A5.2, A5.3, A5.7, B8.2, B8.6).

The database is the authority against double booking: allocation_rooms carries an exclusion
constraint per room over active (HELD or CONFIRMED) allocations. Application checks here only
produce friendlier messages; they never replace the constraint.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import AllocationRoom, InventoryAllocation, Room
from app.services.audit import write_audit
from app.services.pricing import active_rooms

ROOM_CONFLICT = "excl_room_overlap"

BUSY_SQL = text("""
SELECT ar.room_id, a.id AS allocation_id, a.allocation_kind::text AS kind, a.status::text AS status,
       a.hold_expires_at, lower(ar.stay_dates) AS start_date, upper(ar.stay_dates) AS end_date,
       a.block_reason, b.booking_reference, b.status::text AS booking_status
  FROM resort_app.allocation_rooms ar
  JOIN resort_app.inventory_allocations a ON a.id = ar.allocation_id
  LEFT JOIN resort_app.bookings b ON b.inventory_allocation_id = a.id
 WHERE a.resort_id = :resort
   AND ar.status IN ('HELD', 'CONFIRMED')
   AND NOT (a.status = 'HELD' AND a.hold_expires_at <= now())
   AND ar.stay_dates && daterange(:start, :end, '[)')
""")


def expire_holds(db: Session) -> list[int]:
    """B8.2: expired holds stop blocking rooms; their pending bookings become EXPIRED.
    Safe to run on several workers at once (row locks + re-checked WHERE clause)."""
    rows = db.execute(text("""
        WITH exp AS (
          UPDATE resort_app.inventory_allocations SET status = 'EXPIRED', updated_at = now()
           WHERE status = 'HELD' AND hold_expires_at <= now()
          RETURNING id)
        UPDATE resort_app.bookings b SET status = 'EXPIRED', updated_at = now()
          FROM exp WHERE b.inventory_allocation_id = exp.id AND b.status = 'PENDING_PAYMENT'
        RETURNING b.id""")).scalars().all()
    for bid in rows:
        db.execute(text("INSERT INTO resort_app.booking_status_history (booking_id, old_status, new_status, "
                        "change_reason) VALUES (:b, 'PENDING_PAYMENT', 'EXPIRED', "
                        "'Hold expired without verified payment')"), {"b": bid})
    return list(rows)


def busy(db: Session, resort_id: int, start: date, end: date) -> list[dict]:
    return [dict(r._mapping) for r in db.execute(BUSY_SQL, {"resort": resort_id, "start": start, "end": end})]


def conflicts(db: Session, resort_id: int, room_ids: list[int], start: date, end: date) -> list[dict]:
    return [b for b in busy(db, resort_id, start, end) if b["room_id"] in set(room_ids)]


def _label(b: dict) -> str:
    if b["kind"] == "DATE_BLOCK":
        return "BLOCKED"
    return "BOOKED" if b["status"] == "CONFIRMED" else "HELD"


RANK = {"BOOKED": 3, "HELD": 2, "BLOCKED": 1}


def day_status(d: date, rooms, taken: list[dict], rooms_separately: bool = True) -> str:
    """13 Dec 2026: one status for the day, as the booking calendars colour it (no references, so guests may see
    it): FREE (everything free), PARTLY (some rooms free), else the strongest of BOOKED, HELD (in progress: dates
    held while the payment is awaited) and BLOCKED.
    20 Dec 2026: when rooms are not let separately (whole villa only) a day with any room taken cannot be booked,
    so it is never PARTLY ("Some rooms free"): it shows as booked, in progress or blocked."""
    hits = [b for b in taken if b["start_date"] <= d < b["end_date"]]
    busy_rooms = {b["room_id"] for b in hits}
    if not busy_rooms:
        return "FREE"
    if rooms_separately and any(r.id not in busy_rooms for r in rooms):
        return "PARTLY"
    return max((_label(b) for b in hits), key=lambda s: RANK[s])


def unavailable_dates(db: Session, resort: Resort, start: date, end: date) -> list[str]:
    """The nights the whole property cannot be booked (for the WhatsApp booking form's calendar)."""
    rooms = active_rooms(db, resort.id)
    taken = busy(db, resort.id, start, end)
    out, d = [], start
    while d < end:
        if day_status(d, rooms, taken) != "FREE":
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def rooms_let_separately(db: Session, resort_id: int, on: date) -> bool:
    """The configuration's room split (CR-6); off (whole villa only) when no configuration covers the date."""
    from app.services.config_service import effective_config
    try:
        return bool(effective_config(db, resort_id, on).rooms_bookable_separately)
    except HTTPException:
        return False


def calendar(db: Session, resort: Resort, start: date, days: int, detail: bool) -> dict:
    """Per-room status for each night. Public view shows only FREE / UNAVAILABLE per room (A5.2:
    availability is informational until a hold is created); each day also has its day_status (no references)."""
    days = max(1, min(days, 62))
    end = start + timedelta(days=days)
    rooms = active_rooms(db, resort.id)
    taken = busy(db, resort.id, start, end)
    separately = rooms_let_separately(db, resort.id, start)
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        cell = {}
        for r in rooms:
            hit = next((b for b in taken if b["room_id"] == r.id and b["start_date"] <= d < b["end_date"]), None)
            if hit is None:
                cell[r.id] = {"status": "FREE"}
            elif detail:
                cell[r.id] = {"status": _label(hit), "reference": hit["booking_reference"],
                              "reason": hit["block_reason"], "allocation_id": hit["allocation_id"],
                              "hold_expires_at": hit["hold_expires_at"]}
            else:
                cell[r.id] = {"status": "UNAVAILABLE"}
        out.append({"date": d, "rooms": cell,
                    "whole_resort_free": all(c["status"] == "FREE" for c in cell.values()),
                    "day_status": day_status(d, rooms, taken, separately)})
    return {"start": start, "days": days,
            "rooms": [{"id": r.id, "code": r.room_code, "name": r.room_name, "max_guests": r.max_guests}
                      for r in rooms],
            "calendar": out}


def insert_allocation(db: Session, alloc: InventoryAllocation, room_ids: list[int], what: str) -> None:
    """Insert an allocation and its rooms inside a savepoint; a clash with an active hold,
    booking or block is reported as HTTP 409 (B8.1 step 6)."""
    sp = db.begin_nested()
    try:
        db.add(alloc)
        db.flush()
        for rid in room_ids:
            db.add(AllocationRoom(allocation_id=alloc.id, room_id=rid))
        db.flush()
        sp.commit()
    except IntegrityError as exc:
        sp.rollback()
        name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if name == ROOM_CONFLICT:
            raise HTTPException(409, {"message": f"The villa is not available for these dates ({what})",
                                      "constraint": name}) from exc
        raise


def stay_range(start: date, end: date) -> Range:
    return Range(start, end, bounds="[)")


# ---------------------------------------------------------------- date blocks (A5.7, B8.6)

def create_block(db: Session, resort: Resort, *, room_ids: list[int] | None, start: date, end: date,
                 reason: str, actor_id: int, can_see_refs: bool) -> InventoryAllocation:
    """Block nights start..end inclusive. A block cannot overlap a hold or a confirmed stay."""
    if end < start:
        raise HTTPException(422, "End date must be on or after the start date")
    rooms = active_rooms(db, resort.id)
    if room_ids:
        valid = {r.id for r in rooms}
        if not set(room_ids) <= valid:
            raise HTTPException(422, "Unknown room in the block request")
        chosen = list(dict.fromkeys(room_ids))
    else:
        chosen = [r.id for r in rooms]
    stop = end + timedelta(days=1)
    clash = conflicts(db, resort.id, chosen, start, stop)
    if clash:
        refs = sorted({c["booking_reference"] or f"block #{c['allocation_id']}" for c in clash})
        raise HTTPException(409, {"message": "The dates overlap an existing hold, booking or block",
                                  "conflicts": refs if can_see_refs else []})
    now = datetime.now(timezone.utc)
    alloc = InventoryAllocation(resort_id=resort.id, stay_dates=stay_range(start, stop), status="CONFIRMED",
                                allocation_kind="DATE_BLOCK", block_reason=reason, created_by_user_id=actor_id,
                                created_at=now, updated_at=now)
    insert_allocation(db, alloc, chosen, "date block")
    write_audit(db, resort_id=resort.id, actor_user_id=actor_id, entity_name="date_block", entity_id=alloc.id,
                action="CREATE", before=None,
                after={"rooms": chosen, "start_date": start, "end_date": end, "reason": reason})
    return alloc


def release_block(db: Session, resort: Resort, block_id: int, actor_id: int) -> InventoryAllocation:
    a = db.get(InventoryAllocation, block_id)
    if a is None or a.resort_id != resort.id or a.allocation_kind != "DATE_BLOCK":
        raise HTTPException(404, "Date block not found")
    if a.status != "CONFIRMED":
        raise HTTPException(409, "Date block is already released")
    a.status, a.updated_at = "RELEASED", datetime.now(timezone.utc)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor_id, entity_name="date_block", entity_id=a.id,
                action="RELEASE", before={"status": "CONFIRMED"}, after={"status": "RELEASED"})
    return a


def list_blocks(db: Session, resort: Resort, include_released: bool = False) -> list[dict]:
    rows = db.execute(text("""
        SELECT a.id, lower(a.stay_dates) AS start_date, upper(a.stay_dates) - 1 AS end_date,
               a.block_reason, a.status::text AS status, a.created_at, u.display_name AS created_by,
               array_agg(r.room_name ORDER BY r.sort_order, r.id) AS rooms,
               array_agg(r.id ORDER BY r.sort_order, r.id) AS room_ids
          FROM resort_app.inventory_allocations a
          JOIN resort_app.allocation_rooms ar ON ar.allocation_id = a.id
          JOIN resort_app.rooms r ON r.id = ar.room_id
          LEFT JOIN resort_app.users u ON u.id = a.created_by_user_id
         WHERE a.resort_id = :r AND a.allocation_kind = 'DATE_BLOCK'
           AND (:all OR a.status = 'CONFIRMED')
         GROUP BY a.id, u.display_name
         ORDER BY lower(a.stay_dates)"""), {"r": resort.id, "all": include_released})
    return [dict(r._mapping) for r in rows]


def room_names(db: Session, ids: list[int]) -> dict[int, str]:
    return {r.id: r.room_name for r in db.query(Room).filter(Room.id.in_(ids or [-1]))}
