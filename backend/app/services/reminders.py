"""Scheduled customer notifications (A12.4), run by the hourly job (B8.10). Each one has a dedupe key, so running
the job again never sends a reminder twice. Channels follow D-36 (WhatsApp with opt-in, otherwise email)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import Booking
from app.services import payments
from app.services.config_service import effective_config, resort_today
from app.services.terms_service import fmt_inr


def _local(resort: Resort, dt: datetime) -> str:
    return dt.astimezone(ZoneInfo(resort.timezone)).strftime("%d %b %Y, %I:%M %p")


def run(db: Session, resort: Resort, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    cfg = effective_config(db, resort.id)
    sent = {"BALANCE_REMINDER": 0, "BALANCE_OVERDUE": 0, "FOOD_REMINDER": 0, "PRE_ARRIVAL": 0}

    # Balance due within the next 2 days
    for b in db.scalars(text("SELECT id FROM resort_app.bookings WHERE resort_id = :r AND status = 'CONFIRMED' "
                             "AND amount_due > 0 AND payment_state <> 'PENDING_BILL' AND next_due_at > :n "
                             "AND next_due_at <= :n + interval '2 days'").bindparams(r=resort.id, n=now)):
        bk = db.get(Booking, b)
        payments._notify(db, bk, "BALANCE_REMINDER",
                         f"A balance of {fmt_inr(bk.amount_due)} for booking {bk.booking_reference} is due by "
                         f"{_local(resort, bk.next_due_at)}. Ask us for a secure payment link, or pay at the resort.",
                         f"Balance due for {bk.booking_reference}", f"BALANCE_REMINDER:{bk.next_due_at:%Y%m%d}")
        sent["BALANCE_REMINDER"] += 1

    # Balance overdue (item 3: unpaid = pending bill)
    for b in db.scalars(text("SELECT id FROM resort_app.bookings WHERE resort_id = :r AND amount_due > 0 "
                             "AND payment_state = 'PENDING_BILL' AND status IN ('CONFIRMED', 'CHECKED_IN', 'CHECKED_OUT')")
                        .bindparams(r=resort.id)):
        bk = db.get(Booking, b)
        payments._notify(db, bk, "BALANCE_OVERDUE",
                         f"The balance of {fmt_inr(bk.amount_due)} for booking {bk.booking_reference} is overdue. "
                         f"Please pay it as soon as possible; our team will contact you.",
                         f"Balance overdue for {bk.booking_reference}", "BALANCE_OVERDUE")
        sent["BALANCE_OVERDUE"] += 1

    # Food choices close within a day and nothing is chosen yet (D-32: no choice = no food service)
    hours = cfg.food_selection_cutoff_hours
    for b in db.scalars(text("""
            SELECT b.id FROM resort_app.bookings b
             WHERE b.resort_id = :r AND b.status = 'CONFIRMED'
               AND ((b.check_in + CAST(:t AS time)) AT TIME ZONE :tz) - make_interval(hours => :h) BETWEEN :n AND :n + interval '1 day'
               AND NOT EXISTS (SELECT 1 FROM resort_app.booking_food_selections s WHERE s.booking_id = b.id
                                AND s.guest_quantity > 0)""")
                        .bindparams(r=resort.id, t=cfg.check_in_time, tz=resort.timezone, h=hours, n=now)):
        bk = db.get(Booking, b)
        deadline = datetime.combine(bk.check_in, cfg.check_in_time, ZoneInfo(resort.timezone)) - timedelta(hours=hours)
        payments._notify(db, bk, "FOOD_REMINDER",
                         f"You have not chosen meals for booking {bk.booking_reference}. Meal choices close "
                         f"{_local(resort, deadline)}; after that there is no food service for meals not chosen. "
                         f"Reply on WhatsApp to ask our team to add meals.",
                         f"Choose your meals for {bk.booking_reference}", "FOOD_REMINDER")
        sent["FOOD_REMINDER"] += 1

    # Pre-arrival information the day before check-in
    tomorrow = resort_today(db, resort.id) + timedelta(days=1)
    directions = db.execute(text("SELECT approved_answer FROM resort_app.chatbot_knowledge_articles WHERE resort_id = :r "
                                 "AND is_active AND lower(topic) LIKE 'directions%' ORDER BY sort_order LIMIT 1"),
                            {"r": resort.id}).scalar()
    for b in db.scalars(text("SELECT id FROM resort_app.bookings WHERE resort_id = :r AND status = 'CONFIRMED' "
                             "AND check_in = :d").bindparams(r=resort.id, d=tomorrow)):
        bk = db.get(Booking, b)
        due = f" Amount still due: {fmt_inr(bk.amount_due)}." if bk.amount_due > 0 else ""
        payments._notify(db, bk, "PRE_ARRIVAL",
                         f"We look forward to welcoming you tomorrow ({bk.check_in:%d %b %Y}) for booking "
                         f"{bk.booking_reference}. Check-in is from {cfg.check_in_time:%I:%M %p}; please bring a photo ID "
                         f"for every adult.{due}" + (f" {directions}" if directions else ""),
                         f"Your stay tomorrow: {bk.booking_reference}", "PRE_ARRIVAL")
        sent["PRE_ARRIVAL"] += 1
    return sent
