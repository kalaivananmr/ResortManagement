"""TEST HELPER: move a hold's expiry time into the past, as if 10 minutes had passed.
The API's background job (every 30 s) then expires it. Usage: python expire_hold.py <reference>"""
import sys

from sqlalchemy import create_engine, text

from app.config import settings

ref = sys.argv[1]
with create_engine(settings.migration_database_url).begin() as c:
    n = c.execute(text(
        "UPDATE resort_app.inventory_allocations SET hold_expires_at = now() - interval '1 second' "
        "WHERE status = 'HELD' AND id = (SELECT inventory_allocation_id FROM resort_app.bookings "
        "WHERE booking_reference = :r)"), {"r": ref}).rowcount
print(f"holds moved to expiry: {n}")
