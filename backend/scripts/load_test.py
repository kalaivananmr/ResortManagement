"""Load and concurrency test (A19: at least 50 concurrent users; B11 "load-test simultaneous attempts for identical
dates"). Runs against the Docker stack (http://localhost:8010), never the live system.

1. 50 simulated users, each repeating: availability calendar -> price quote (with and without a promo code).
   Reports requests per second and response times (median, 95th percentile, max) and errors.
2. 50 verified guests try to hold the SAME room for the SAME night at the same moment: exactly one may succeed
   (DB-003 at scale); the losing 49 must get "not available" (409), never a second booking.

The per-IP limits (A5.10) would stop 50 guests from one machine, so they are raised for the test and restored after,
directly in the test database. Results: reports/load-test.json.
Usage: backend/.venv/Scripts/python backend/scripts/load_test.py
"""
import json
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import create_engine, text

API = "http://localhost:8010"
USERS = 50
ROUNDS = 20
PREFIX = f"+9170{int(time.time()) % 10000:04d}"     # fresh numbers each run (OTP limit per number)
ROOT = Path(__file__).resolve().parents[2]
MIG = create_engine("postgresql+psycopg://resort_migrator:migrator_dev_pw@localhost:55433/resort")


def pct(values, p):
    s = sorted(values)
    return round(s[min(len(s) - 1, int(len(s) * p))] * 1000, 1)


def browse(stay: dict) -> tuple[list[float], list[float], int]:
    av, qt, errors = [], [], 0
    with httpx.Client(base_url=API, timeout=30) as c:
        for i in range(ROUNDS):
            t = time.perf_counter()
            r = c.get("/api/availability", params={"start": stay["check_in"], "days": 14})
            av.append(time.perf_counter() - t)
            errors += r.status_code != 200
            t = time.perf_counter()
            r = c.post("/api/quotes", json={**stay, **({"promo_code": "WELCOME10"} if i % 2 else {})})
            qt.append(time.perf_counter() - t)
            errors += r.status_code != 200
    return av, qt, errors


def verified_guest(c: httpx.Client, n: int) -> str:
    mobile = f"{PREFIX}{n:04d}"
    code = c.post("/api/auth/otp/request", json={"mobile": mobile}).json()["dev_code"]
    return c.post("/api/auth/otp/verify", json={"mobile": mobile, "code": code}).json()["guest_token"]


def main() -> int:
    stay = {"check_in": "2027-03-27", "check_out": "2027-03-28", "room_ids": [], "whole_resort": False, "adults": 2,
            "child_ages": []}
    with httpx.Client(base_url=API) as c:
        rooms = {r["code"]: r["id"] for r in c.get("/api/rooms").json()}
    stay["room_ids"] = [rooms["R1"]]

    # ---- 1. 50 concurrent users browsing and pricing
    t0 = time.perf_counter()
    with ThreadPoolExecutor(USERS) as ex:
        results = list(ex.map(lambda _: browse(stay), range(USERS)))
    elapsed = time.perf_counter() - t0
    av = [x for r in results for x in r[0]]
    qt = [x for r in results for x in r[1]]
    errors = sum(r[2] for r in results)
    browse_out = {"users": USERS, "requests": len(av) + len(qt), "seconds": round(elapsed, 1),
                  "requests_per_second": round((len(av) + len(qt)) / elapsed, 1), "errors": errors,
                  "availability_ms": {"median": round(statistics.median(av) * 1000, 1), "p95": pct(av, 0.95),
                                      "max": round(max(av) * 1000, 1)},
                  "quote_ms": {"median": round(statistics.median(qt) * 1000, 1), "p95": pct(qt, 0.95),
                               "max": round(max(qt) * 1000, 1)}}
    print("browse:", json.dumps(browse_out))

    # ---- 2. 50 guests race for the same room and night
    with MIG.begin() as db:
        cfg = db.execute(text("SELECT id, otp_requests_per_ip_per_hour, holds_per_ip_per_hour FROM resort_app.resort_configuration "
                              "WHERE effective_from <= CURRENT_DATE ORDER BY effective_from DESC LIMIT 1")).first()
        db.execute(text("UPDATE resort_app.resort_configuration SET otp_requests_per_ip_per_hour = 10000, "
                        "holds_per_ip_per_hour = NULL WHERE id = :i"), {"i": cfg.id})
    try:
        with httpx.Client(base_url=API, timeout=60) as c:
            tokens = [verified_guest(c, n) for n in range(USERS)]
        gate = threading.Barrier(USERS)

        def try_hold(tok: str) -> tuple[int, float]:
            with httpx.Client(base_url=API, timeout=60) as c:
                gate.wait()
                t = time.perf_counter()
                r = c.post("/api/holds", json={**stay, "full_name": "Load Test Guest", "accept_terms": True},
                           headers={"X-Guest-Token": tok})
                return r.status_code, time.perf_counter() - t

        with ThreadPoolExecutor(USERS) as ex:
            race = list(ex.map(try_hold, tokens))
    finally:
        with MIG.begin() as db:
            db.execute(text("UPDATE resort_app.resort_configuration SET otp_requests_per_ip_per_hour = :o, "
                            "holds_per_ip_per_hour = :h WHERE id = :i"),
                       {"o": cfg.otp_requests_per_ip_per_hour, "h": cfg.holds_per_ip_per_hour, "i": cfg.id})
            # release the winning hold so the test leaves no booking behind
            db.execute(text("UPDATE resort_app.inventory_allocations SET hold_expires_at = now() - interval '1 second' "
                            "WHERE status = 'HELD' AND customer_id IN (SELECT id FROM resort_app.customers "
                            "WHERE mobile_e164 LIKE :p)"), {"p": PREFIX + "%"})
    codes = [r[0] for r in race]
    held = db_count = None
    with MIG.connect() as db:
        db_count = db.execute(text("SELECT count(*) FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id "
                                   "WHERE c.mobile_e164 LIKE :p AND b.check_in = DATE '2027-03-27'"), {"p": PREFIX + "%"}).scalar()
    race_out = {"guests": USERS, "succeeded": codes.count(201), "refused_409": codes.count(409),
                "other": sorted({c for c in codes if c not in (201, 409)}), "bookings_created": db_count,
                "slowest_ms": round(max(r[1] for r in race) * 1000, 1)}
    print("race:", json.dumps(race_out))
    ok = errors == 0 and race_out["succeeded"] == 1 and race_out["refused_409"] == USERS - 1
    out = {"run_at": datetime.now(timezone.utc).isoformat(), "passed": ok, "browse": browse_out, "race": race_out,
           "note": "Docker stack on one Windows workstation (API with one worker process, PostgreSQL 16)."}
    (ROOT / "reports" / "load-test.json").write_text(json.dumps(out, indent=2))
    print("PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
