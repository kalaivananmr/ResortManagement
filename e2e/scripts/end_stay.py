"""TEST HELPER (time travel): make a booking's stay end yesterday, as if the guest had checked out,
so the tax invoice (issued at check-out, D-27) can be tested today. The nightly price lines move by
the same number of days so the invoice stays consistent. Usage: python end_stay.py <reference>"""
import sys

from sqlalchemy import create_engine, text

from app.config import settings

with create_engine(settings.migration_database_url).begin() as c:
    row = c.execute(text("SELECT id, check_in, check_out FROM resort_app.bookings WHERE booking_reference = :r"),
                    {"r": sys.argv[1]}).one()
    shift = c.execute(text("SELECT (CURRENT_DATE - 1) - CAST(:co AS date)"), {"co": row.check_out}).scalar()
    c.execute(text("UPDATE resort_app.booking_price_lines SET service_date = service_date + :s WHERE booking_id = :b"),
              {"s": shift, "b": row.id})
    n = c.execute(text("UPDATE resort_app.bookings SET check_in = check_in + :s, check_out = check_out + :s "
                       "WHERE id = :b"), {"s": shift, "b": row.id}).rowcount
print(f"stays moved: {n}")
