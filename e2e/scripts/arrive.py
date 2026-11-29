"""TEST HELPER (time travel): make a booking's stay start yesterday (same number of nights), so check-in,
check-out and no-show can be tested today. Price lines and payment due dates move by the same number of
days. Usage: python arrive.py <reference>"""
import sys

from sqlalchemy import create_engine, text

from app.config import settings

with create_engine(settings.migration_database_url).begin() as c:
    b = c.execute(text("SELECT id, check_in FROM resort_app.bookings WHERE booking_reference = :r"),
                  {"r": sys.argv[1]}).one()
    shift = c.execute(text("SELECT (CURRENT_DATE - 1) - CAST(:d AS date)"), {"d": b.check_in}).scalar()
    c.execute(text("UPDATE resort_app.booking_price_lines SET service_date = service_date + :s WHERE booking_id = :b"),
              {"s": shift, "b": b.id})
    c.execute(text("UPDATE resort_app.booking_payment_schedule SET due_at = due_at + make_interval(days => :s) "
                   "WHERE booking_id = :b AND payment_component IN ('BALANCE', 'ADDITIONAL')"), {"s": shift, "b": b.id})
    n = c.execute(text("UPDATE resort_app.bookings SET check_in = CURRENT_DATE - 1, check_out = check_out + :s, "
                       "next_due_at = next_due_at + make_interval(days => :s) WHERE id = :b"),
                  {"s": shift, "b": b.id}).rowcount
print(f"stays moved: {n}")
