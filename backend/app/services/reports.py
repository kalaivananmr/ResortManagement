"""Reports (A21, B8.11 GET /reports/{code}) with CSV export. Role-based: operational reports for all
employees with reports.view; money reports (payments, GST) for Accounts and the Administrator."""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Resort

REPORTS = {
    "arrivals-departures": ("Arrivals and departures", "reports.view"),
    "balances": ("Balances due and pending bills", "reports.view"),
    "cancellations": ("Cancellations and no-shows", "reports.view"),
    "payments": ("Payments and refunds", "finance.reconcile"),
    "gst-summary": ("Tax (GST) summary for filing", "finance.reconcile"),
    "kitchen-sheet": ("Daily kitchen meal sheet", "reports.view"),
}


def run(db: Session, resort: Resort, code: str, start: date, end: date) -> dict:
    if code not in REPORTS:
        raise HTTPException(404, "Unknown report")
    if end < start:
        raise HTTPException(422, "The end date is before the start date")
    p = {"r": resort.id, "s": start, "e": end}
    if code == "kitchen-sheet":
        from app.services.food import kitchen_sheet
        ks = kitchen_sheet(db, resort, start, end)
        cols = ["Date", "Meal", "Option", "Persons", "Bookings (persons, rooms, dietary notes)"]
        rows = [[e["date"], e["meal"], e["option"], e["persons"],
                 "; ".join(f"{b['reference']} {b['guest']} ({b['persons']}, {b['rooms']}"
                           f"{', ' + b['instructions'] if b['instructions'] else ''})" for b in e["bookings"])]
                for e in ks["lines"]]
        return {"code": code, "title": REPORTS[code][0], "start": start, "end": end, "columns": cols, "rows": rows}
    if code == "arrivals-departures":
        cols = ["Movement", "Date", "Reference", "Guest", "Mobile", "Rooms", "Guests", "Status", "Payment state", "Amount due"]
        rows = db.execute(text("""
            SELECT m.kind, m.day, b.booking_reference, c.full_name, c.mobile_e164,
                   (SELECT string_agg(r.room_name, ', ' ORDER BY r.sort_order) FROM resort_app.allocation_rooms ar
                     JOIN resort_app.rooms r ON r.id = ar.room_id WHERE ar.allocation_id = b.inventory_allocation_id),
                   b.guest_count, b.status::text, b.payment_state::text, b.amount_due
              FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id
              CROSS JOIN LATERAL (VALUES ('Arrival', b.check_in), ('Departure', b.check_out)) m(kind, day)
             WHERE b.resort_id = :r AND m.day BETWEEN :s AND :e
               AND b.status IN ('CONFIRMED', 'CHECKED_IN', 'CHECKED_OUT')
             ORDER BY m.day, m.kind, b.booking_reference"""), p).all()
    elif code == "balances":
        cols = ["Reference", "Guest", "Mobile", "Check-in", "Check-out", "Status", "Total", "Paid", "Due", "Due by",
                "Payment state"]
        rows = db.execute(text("""
            SELECT b.booking_reference, c.full_name, c.mobile_e164, b.check_in, b.check_out, b.status::text,
                   b.total_amount, b.amount_paid - b.amount_refunded, b.amount_due, b.next_due_at, b.payment_state::text
              FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id
             WHERE b.resort_id = :r AND b.amount_due > 0 AND b.status IN ('CONFIRMED', 'CHECKED_IN', 'CHECKED_OUT')
               AND b.check_in <= :e AND b.check_out >= :s
             ORDER BY (b.payment_state = 'PENDING_BILL') DESC, b.next_due_at"""), p).all()
    elif code == "cancellations":
        cols = ["Date", "Reference", "Guest", "Stay", "Outcome", "By", "Reason", "Paid", "Refunded"]
        rows = db.execute(text("""
            SELECT COALESCE(b.cancelled_at, b.updated_at)::date, b.booking_reference, c.full_name,
                   b.check_in || ' to ' || b.check_out, b.status::text, COALESCE(b.cancelled_by, 'STAFF'),
                   COALESCE(b.cancellation_reason, (SELECT change_reason FROM resort_app.booking_status_history h
                     WHERE h.booking_id = b.id AND h.new_status = 'NO_SHOW' LIMIT 1)),
                   b.amount_paid, b.amount_refunded
              FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id
             WHERE b.resort_id = :r AND b.status IN ('CANCELLED', 'NO_SHOW')
               AND COALESCE(b.cancelled_at, b.updated_at)::date BETWEEN :s AND :e ORDER BY 1, 2"""), p).all()
    elif code == "payments":
        cols = ["Date", "Type", "Reference", "Booking", "For", "Method", "Online/at resort", "Status", "Amount"]
        rows = db.execute(text("""
            SELECT p.verified_at::date, 'Payment', COALESCE(p.offline_reference, p.provider_payment_id), b.booking_reference,
                   p.payment_kind::text, p.method::text, CASE WHEN p.is_offline THEN 'At resort' ELSE 'Online' END,
                   p.status::text, p.amount
              FROM resort_app.payments p JOIN resort_app.bookings b ON b.id = p.booking_id
             WHERE b.resort_id = :r AND p.verified_at::date BETWEEN :s AND :e
            UNION ALL
            SELECT f.updated_at::date, 'Refund', f.provider_refund_id, b.booking_reference, f.refund_type, f.method::text,
                   CASE WHEN p.is_offline THEN 'At resort' ELSE 'Online' END, f.status, -f.amount
              FROM resort_app.refunds f JOIN resort_app.payments p ON p.id = f.payment_id
              JOIN resort_app.bookings b ON b.id = p.booking_id
             WHERE b.resort_id = :r AND f.status = 'SUCCESS' AND f.updated_at::date BETWEEN :s AND :e
             ORDER BY 1, 2"""), p).all()
    else:  # gst-summary
        docs = db.execute(text("""
            SELECT i.issued_at::date, i.document_type, i.document_number, b.booking_reference, i.taxable_amount,
                   i.tax_amount, i.total_amount, i.tax_breakdown
              FROM resort_app.invoices i JOIN resort_app.bookings b ON b.id = i.booking_id
             WHERE b.resort_id = :r AND i.issued_at::date BETWEEN :s AND :e ORDER BY i.issued_at, i.id"""), p).all()
        cols = ["Date", "Document", "Number", "Booking", "Taxable value", "Tax", "Total"]
        sign = {"INVOICE": 1, "CREDIT_NOTE": -1}
        rows = [(d[0], "Tax invoice" if d[1] == "INVOICE" else "Credit note", d[2], d[3], sign[d[1]] * d[4],
                 sign[d[1]] * d[5], sign[d[1]] * d[6]) for d in docs]
        by_rate: dict[tuple, dict] = defaultdict(lambda: {"taxable": Decimal(0), "tax": Decimal(0)})
        for d in docs:
            for t in d[7].get("taxes", []) if d[1] == "INVOICE" else []:
                k = (t["tax_name"], Decimal(t["rate"]))
                by_rate[k]["taxable"] += Decimal(t["taxable"])
                by_rate[k]["tax"] += Decimal(t["amount"])
        totals = {"taxable": sum((r[4] for r in rows), Decimal(0)), "tax": sum((r[5] for r in rows), Decimal(0)),
                  "total": sum((r[6] for r in rows), Decimal(0)),
                  "by_rate": [{"tax_name": k[0], "rate": k[1], **v} for k, v in sorted(by_rate.items())]}
        return {"code": code, "title": REPORTS[code][0], "start": start, "end": end, "columns": cols,
                "rows": [list(r) for r in rows], "totals": totals}
    return {"code": code, "title": REPORTS[code][0], "start": start, "end": end, "columns": cols,
            "rows": [list(r) for r in rows]}


def to_csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(report["columns"])
    for r in report["rows"]:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue()
