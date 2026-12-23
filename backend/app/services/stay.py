"""How a booking's dates are shown (23 Dec 2026).

A corporate day outing is stored as check-in D, check-out D + 1 so the day is blocked like a night by the
availability rules, but it is one day only: it is shown, billed and run as that day, and the next day appears
nowhere (it stays free for other bookings)."""
from datetime import date

CORPORATE = "CORPORATE"


def is_day_outing(b) -> bool:
    return getattr(b, "package_code", None) == CORPORATE


def last_day(b) -> date:
    """The last date of the booking: the outing day itself, or the check-out date of a stay."""
    return b.check_in if is_day_outing(b) else b.check_out


def nights(b) -> int:
    return 0 if is_day_outing(b) else (b.check_out - b.check_in).days


def stay_text(b, *, year_on_start: bool = False) -> str:
    """"23 Dec 2026 (day outing)" or "23 Dec to 25 Dec 2026"."""
    if is_day_outing(b):
        return f"{b.check_in:%d %b %Y} (day outing)"
    start = f"{b.check_in:%d %b %Y}" if year_on_start else f"{b.check_in:%d %b}"
    return f"{start} to {b.check_out:%d %b %Y}"
