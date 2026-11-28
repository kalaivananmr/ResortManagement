"""Guest classification and occupancy validation (A4).

Adult = older than `child_max_age`; child = `child_max_age` or under (decided
27 Nov 2026, limit 12, admin-configurable). No occupancy value is hard-coded:
every limit is read from the configuration effective on the stay date.
"""
from datetime import date

from sqlalchemy.orm import Session

from app.services.config_service import effective_config


def classify(age: int, child_max_age: int) -> str:
    return "CHILD" if age <= child_max_age else "ADULT"


def check_occupancy(db: Session, resort_id: int, ages: list[int], on: date | None = None) -> dict:
    cfg = effective_config(db, resort_id, on)
    guests = [{"age": a, "guest_type": classify(a, cfg.child_max_age)} for a in ages]
    adults = sum(g["guest_type"] == "ADULT" for g in guests)
    children = len(guests) - adults
    total = len(guests)
    violations = []
    if total == 0:
        violations.append("At least one guest is required")
    if total > cfg.max_total_guests:
        violations.append(f"Total guests {total} exceeds the maximum of {cfg.max_total_guests}")
    if cfg.max_adults is not None and adults > cfg.max_adults:
        violations.append(f"Adults {adults} exceeds the maximum of {cfg.max_adults}")
    if cfg.max_children is not None and children > cfg.max_children:
        violations.append(f"Children {children} exceeds the maximum of {cfg.max_children}")
    if cfg.min_total_guests is not None and 0 < total < cfg.min_total_guests:
        violations.append(f"Total guests {total} is below the minimum of {cfg.min_total_guests}")
    return {
        "configuration_id": cfg.id,
        "child_max_age": cfg.child_max_age,
        "limits": {"max_total_guests": cfg.max_total_guests, "max_adults": cfg.max_adults,
                   "max_children": cfg.max_children, "min_total_guests": cfg.min_total_guests},
        "guests": guests,
        "adult_count": adults,
        "child_count": children,
        "guest_count": total,
        "valid": not violations,
        "violations": violations,
    }
