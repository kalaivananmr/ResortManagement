"""Change request of 14 Dec 2026 (second, release 1.9.0): an enquiry can be for a corporate day outing as well as
a whole-villa stay; it is quoted by the corporate package and "Make booking" opens it as a corporate booking.
Uses week 205 (Tuesday) for quotes only, like the corporate tests of 8 Dec."""
from datetime import timedelta
from decimal import Decimal

from tests.booking_helpers import TUE, new_mobile, night
from tests.test_cr_dec08 import corporate  # noqa: F401 - fixture

D = Decimal


def _enquiry(client, h, **stay):
    r = client.post("/api/staff/enquiries", headers=h["reservations1"],
                    json={"full_name": "Acme Outing", "mobile": new_mobile(), "channel": "VOICE", **stay})
    assert r.status_code == 201, r.text
    return r.json()


def test_corporate_enquiry_is_quoted_by_the_package(client, h, corporate):  # noqa: F811
    day = night(TUE, 205)
    e = _enquiry(client, h, check_in=str(day), check_out=str(day + timedelta(days=1)), adults=20, child_ages=[],
                 room_ids=[], whole_resort=True, package="CORPORATE")
    assert e["package"] == "CORPORATE" and e["status"] == "QUOTED"
    assert e["availability_result"] == f"Available: corporate day outing on {day:%d %b %Y}, 20 persons"
    q = client.post("/api/quotes", json={"check_in": str(day), "check_out": str(day + timedelta(days=1)), "adults": 20,
                                         "child_ages": [], "room_ids": [], "whole_resort": True,
                                         "package": "CORPORATE"}).json()
    assert D(str(e["quoted_total"])) == D(str(q["total"]))
    got = client.get(f"/api/staff/enquiries/{e['id']}", headers=h["reservations1"]).json()
    assert got["package"] == "CORPORATE" and got["adults"] == 20
    listed = client.get("/api/staff/enquiries", headers=h["reservations1"]).json()
    assert next(x for x in listed if x["id"] == e["id"])["package"] == "CORPORATE"


def test_corporate_enquiry_below_the_minimum_says_why(client, h, corporate):  # noqa: F811
    day = night(TUE, 205)
    e = _enquiry(client, h, check_in=str(day), adults=5, package="CORPORATE")   # check-out filled in: one day
    assert e["status"] == "OPEN" and e["quoted_total"] is None
    assert "at least 10 persons" in e["availability_result"]


def test_stay_enquiry_is_unchanged(client, h):
    day = night(TUE, 205) + timedelta(days=7)
    e = _enquiry(client, h, check_in=str(day), check_out=str(day + timedelta(days=1)), adults=2, whole_resort=True)
    assert e["package"] is None and e["availability_result"].startswith(("Available", "Not available"))
    r = client.post("/api/staff/enquiries", headers=h["reservations1"],
                    json={"full_name": "X Y", "mobile": new_mobile(), "package": "WEDDING"})
    assert r.status_code == 422
