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
    # Phase 8: the P2 reports of A21
    "occupancy-revenue": ("Occupancy and revenue by period and date type", "finance.reconcile"),
    "enquiry-conversion": ("Enquiry conversion by channel; WhatsApp handovers", "reports.view"),
    "cancellations-by-tier": ("Cancellations by tier and reason", "reports.view"),
    "reconciliation": ("Payments: reconciliation mismatches", "finance.reconcile"),
    "discounts": ("Discounts given", "finance.reconcile"),
}
REVENUE_STATUSES = ("CONFIRMED", "CHECKED_IN", "CHECKED_OUT", "NO_SHOW")
CURRENT_LINES = ("l.amendment_id IS NOT DISTINCT FROM (SELECT max(x.amendment_id) FROM resort_app.booking_price_lines x "
                 "WHERE x.booking_id = b.id)")


def run(db: Session, resort: Resort, code: str, start: date, end: date) -> dict:
    if code not in REPORTS:
        raise HTTPException(404, "Unknown report")
    if end < start:
        raise HTTPException(422, "The end date is before the start date")
    p = {"r": resort.id, "s": start, "e": end}
    if code == "kitchen-sheet":
        from app.services.food import kitchen_sheet
        ks = kitchen_sheet(db, resort, start, end)
        cols = ["Date", "Meal", "Option", "Persons", "Bookings (persons, booked for, dietary notes)"]
        rows = [[e["date"], e["meal"], e["option"], e["persons"],
                 "; ".join(f"{b['reference']} {b['guest']} ({b['persons']}, {b['rooms']}"
                           f"{', ' + b['instructions'] if b['instructions'] else ''})" for b in e["bookings"])]
                for e in ks["lines"]]
        return {"code": code, "title": REPORTS[code][0], "start": start, "end": end, "columns": cols, "rows": rows}
    if code in P2:
        return P2[code](db, resort, code, p)
    if code == "arrivals-departures":
        cols = ["Movement", "Date", "Reference", "Guest", "Mobile", "Booked for", "Guests", "Status", "Payment state", "Amount due"]
        rows = db.execute(text("""
            SELECT m.kind, m.day, b.booking_reference, c.full_name, c.mobile_e164,
                   (CASE WHEN b.whole_resort THEN (SELECT 'Whole ' || lower(rs.property_type) FROM resort_app.resorts rs WHERE rs.id = b.resort_id)
                     ELSE (SELECT string_agg(r.room_name, ', ' ORDER BY r.sort_order) FROM resort_app.allocation_rooms ar
                     JOIN resort_app.rooms r ON r.id = ar.room_id WHERE ar.allocation_id = b.inventory_allocation_id) END),
                   b.guest_count, b.status::text, b.payment_state::text, b.amount_due
              FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id
              CROSS JOIN LATERAL (VALUES ('Arrival', b.check_in), ('Departure', CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in ELSE b.check_out END)) m(kind, day)
             WHERE b.resort_id = :r AND m.day BETWEEN :s AND :e
               AND b.status IN ('CONFIRMED', 'CHECKED_IN', 'CHECKED_OUT')
             ORDER BY m.day, m.kind, b.booking_reference"""), p).all()
    elif code == "balances":
        cols = ["Reference", "Guest", "Mobile", "Check-in", "Check-out", "Status", "Total", "Paid", "Due", "Due by",
                "Payment state"]
        rows = db.execute(text("""
            SELECT b.booking_reference, c.full_name, c.mobile_e164, b.check_in, (CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in ELSE b.check_out END) AS check_out, b.status::text,
                   b.total_amount, b.amount_paid - b.amount_refunded, b.amount_due, b.next_due_at, b.payment_state::text
              FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id
             WHERE b.resort_id = :r AND b.amount_due > 0 AND b.status IN ('CONFIRMED', 'CHECKED_IN', 'CHECKED_OUT')
               AND b.check_in <= :e AND b.check_out >= :s
             ORDER BY (b.payment_state = 'PENDING_BILL') DESC, b.next_due_at"""), p).all()
    elif code == "cancellations":
        cols = ["Date", "Reference", "Guest", "Stay", "Outcome", "By", "Reason", "Paid", "Refunded"]
        rows = db.execute(text("""
            SELECT COALESCE(b.cancelled_at, b.updated_at)::date, b.booking_reference, c.full_name,
                   (CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in || ' (day outing)' ELSE b.check_in || ' to ' || b.check_out END), b.status::text, COALESCE(b.cancelled_by, 'STAFF'),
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


# ---------------------------------------------------------------- P2 reports (A21, Phase 8)

def _out(code, start_end, cols, rows, totals=None):
    out = {"code": code, "title": REPORTS[code][0], "start": start_end["s"], "end": start_end["e"], "columns": cols,
           "rows": [list(r) for r in rows]}
    if totals is not None:
        out["totals"] = totals
    return out


def occupancy_revenue(db: Session, resort: Resort, code: str, p: dict) -> dict:
    """Per month and date type (special date / weekend = Friday and Saturday nights / weekday): room-nights available
    and sold, occupancy, and revenue before tax (after discounts) for confirmed, in-house, departed and no-show stays."""
    rows = db.execute(text(f"""
        WITH days AS (
          SELECT d::date AS day,
                 CASE WHEN EXISTS (SELECT 1 FROM resort_app.special_dates s WHERE s.resort_id = :r AND s.superseded_at IS NULL
                                    AND d::date BETWEEN s.start_date AND s.end_date) THEN 'Special date'
                      WHEN extract(dow FROM d) IN (5, 6) THEN 'Weekend' ELSE 'Weekday' END AS day_type
            FROM generate_series(CAST(:s AS date), CAST(:e AS date), interval '1 day') d),
        rooms AS (SELECT count(*) AS n FROM resort_app.rooms WHERE resort_id = :r AND is_active),
        sold AS (
          SELECT l.service_date AS day,
                 sum(CASE l.line_type WHEN 'ROOM_NIGHT' THEN 1 WHEN 'WHOLE_RESORT_NIGHT' THEN (SELECT n FROM rooms) ELSE 0 END) AS room_nights,
                 sum(l.line_total) FILTER (WHERE l.line_type IN ('ROOM_NIGHT', 'WHOLE_RESORT_NIGHT')) AS rooms_rev,
                 sum(l.line_total) FILTER (WHERE l.line_type LIKE 'EXTRA_%') AS extra_rev,
                 sum(l.line_total) FILTER (WHERE l.line_type = 'FOOD') AS food_rev,
                 sum(l.line_total) FILTER (WHERE l.line_type NOT IN ('ROOM_NIGHT', 'WHOLE_RESORT_NIGHT', 'FOOD')
                                             AND l.line_type NOT LIKE 'EXTRA_%') AS other_rev,
                 sum(l.discount_amount) AS discounts
            FROM resort_app.bookings b JOIN resort_app.booking_price_lines l ON l.booking_id = b.id AND {CURRENT_LINES}
           WHERE b.resort_id = :r AND b.status::text = ANY(:st) AND l.service_date BETWEEN :s AND :e
           GROUP BY l.service_date)
        SELECT to_char(d.day, 'YYYY-MM') AS period, d.day_type, count(*) AS nights,
               count(*) * (SELECT n FROM rooms) AS available, COALESCE(sum(s.room_nights), 0) AS sold,
               COALESCE(sum(s.rooms_rev), 0), COALESCE(sum(s.extra_rev), 0), COALESCE(sum(s.food_rev), 0),
               COALESCE(sum(s.other_rev), 0), COALESCE(sum(s.discounts), 0)
          FROM days d LEFT JOIN sold s ON s.day = d.day
         GROUP BY 1, 2 ORDER BY 1, CASE d.day_type WHEN 'Weekday' THEN 1 WHEN 'Weekend' THEN 2 ELSE 3 END"""),
        {**p, "st": list(REVENUE_STATUSES)}).all()
    cols = ["Period", "Date type", "Nights", "Room-nights available", "Room-nights sold", "Occupancy %",
            "Rooms (after discount)", "Extra guests", "Food", "Other charges", "Total before tax", "Discounts given"]
    out, tot = [], {"available": 0, "sold": 0, "revenue": Decimal(0), "discounts": Decimal(0)}
    for r in rows:
        total = r[5] + r[6] + r[7] + r[8]
        occ = round(Decimal(r[4]) * 100 / r[3], 1) if r[3] else Decimal(0)
        out.append([r[0], r[1], r[2], r[3], r[4], occ, r[5], r[6], r[7], r[8], total, r[9]])
        tot["available"] += r[3]
        tot["sold"] += r[4]
        tot["revenue"] += total
        tot["discounts"] += r[9]
    tot["occupancy"] = round(Decimal(tot["sold"]) * 100 / tot["available"], 1) if tot["available"] else Decimal(0)
    return _out(code, p, cols, out, tot)


def enquiry_conversion(db: Session, resort: Resort, code: str, p: dict) -> dict:
    rows = db.execute(text("""
        WITH e AS (SELECT e.channel::text AS channel, e.enquiry_status,
                          EXISTS (SELECT 1 FROM resort_app.bookings b WHERE b.enquiry_id = e.id) AS booked
                     FROM resort_app.enquiries e
                    WHERE e.resort_id = :r AND e.request_type IS NULL AND e.created_at::date BETWEEN :s AND :e),
             w AS (SELECT count(*) FILTER (WHERE handover_reason IS NOT NULL) AS handovers FROM resort_app.whatsapp_conversations
                    WHERE resort_id = :r AND created_at::date BETWEEN :s AND :e)
        SELECT channel, count(*), count(*) FILTER (WHERE enquiry_status IN ('QUOTED', 'FOLLOW_UP', 'CONVERTED') OR booked),
               count(*) FILTER (WHERE booked OR enquiry_status = 'CONVERTED'), count(*) FILTER (WHERE enquiry_status = 'LOST')
          FROM e GROUP BY channel ORDER BY channel"""), p).all()
    cols = ["Channel", "Enquiries", "Quoted", "Converted to bookings", "Lost", "Conversion %"]
    out = [[r[0], r[1], r[2], r[3], r[4], round(Decimal(r[3]) * 100 / r[1], 1) if r[1] else 0] for r in rows]
    # bookings made directly (no enquiry), by channel - D-39 walk-in is its own channel
    direct = db.execute(text("SELECT booking_channel::text, count(*) FROM resort_app.bookings WHERE resort_id = :r AND "
                             "enquiry_id IS NULL AND created_at::date BETWEEN :s AND :e AND status::text <> 'EXPIRED' "
                             "GROUP BY 1 ORDER BY 1"), p).all()
    handovers = db.execute(text("SELECT COALESCE(handover_reason, 'NONE'), count(*) FROM resort_app.whatsapp_conversations "
                                "WHERE resort_id = :r AND created_at::date BETWEEN :s AND :e GROUP BY 1 ORDER BY 2 DESC"), p).all()
    total_conv = sum(h[1] for h in handovers)
    return _out(code, p, cols, out, {
        "direct_bookings": [{"channel": d[0], "bookings": d[1]} for d in direct],
        "whatsapp_conversations": total_conv,
        "handovers": [{"reason": h[0], "count": h[1]} for h in handovers if h[0] != "NONE"]})


def cancellations_by_tier(db: Session, resort: Resort, code: str, p: dict) -> dict:
    rows = db.execute(text("""
        SELECT COALESCE(b.cancelled_by, 'STAFF') AS by_whom,
               CASE WHEN b.status = 'NO_SHOW' THEN 'No-show'
                    WHEN b.cancelled_by = 'RESORT' THEN 'Resort cancellation (D-18)'
                    ELSE COALESCE('Tier ' || (a.after_data->'tier'->>'tier') || ' (' ||
                                  (a.after_data->'tier'->>'refund_percentage') || '%)', 'No tier (before payment)') END AS tier,
               COALESCE(NULLIF(trim(b.cancellation_reason), ''), (SELECT change_reason FROM resort_app.booking_status_history h
                         WHERE h.booking_id = b.id AND h.new_status = 'NO_SHOW' LIMIT 1), '-') AS reason,
               count(*), sum(b.amount_paid), sum(b.amount_refunded)
          FROM resort_app.bookings b
          LEFT JOIN LATERAL (SELECT after_data FROM resort_app.audit_logs x WHERE x.entity_name = 'bookings'
                              AND x.entity_id = b.booking_reference AND x.action = 'CANCEL' ORDER BY x.id DESC LIMIT 1) a ON TRUE
         WHERE b.resort_id = :r AND b.status IN ('CANCELLED', 'NO_SHOW')
           AND COALESCE(b.cancelled_at, b.updated_at)::date BETWEEN :s AND :e
         GROUP BY 1, 2, 3 ORDER BY 2, 4 DESC"""), p).all()
    return _out(code, p, ["Cancelled by", "Tier", "Reason", "Bookings", "Paid", "Refunded"], rows)


def reconciliation_items(db: Session, resort: Resort, code: str, p: dict) -> dict:
    rows = db.execute(text("""
        SELECT i.settlement_date, i.mismatch_type, i.status, COALESCE(b.booking_reference, '-'), i.provider_reference,
               i.resolution_notes, COALESCE(u.display_name, '-')
          FROM resort_app.payment_reconciliation_items i LEFT JOIN resort_app.payments py ON py.id = i.payment_id
          LEFT JOIN resort_app.bookings b ON b.id = py.booking_id LEFT JOIN resort_app.users u ON u.id = i.resolved_by_user_id
         WHERE i.settlement_date BETWEEN :s AND :e ORDER BY (i.status = 'OPEN') DESC, i.settlement_date, i.id"""), p).all()
    return _out(code, p, ["Date", "Mismatch", "Status", "Booking", "Gateway reference", "Note", "Resolved by"], rows)


def discounts_given(db: Session, resort: Resort, code: str, p: dict) -> dict:
    rows = db.execute(text("""
        SELECT b.created_at::date, b.booking_reference, b.status::text,
               CASE WHEN b.manual_discount_flat IS NOT NULL THEN 'Manual Rs ' || b.manual_discount_flat
                    WHEN b.manual_discount_percent IS NOT NULL THEN 'Manual ' || b.manual_discount_percent || '%'
                    ELSE d.rule_name END, COALESCE(b.discount_code, '-'), COALESCE(u.display_name, '-'),
               COALESCE(b.manual_discount_reason, '-'), b.discount_amount, b.total_amount
          FROM resort_app.bookings b LEFT JOIN resort_app.discount_rules d ON d.id = b.discount_rule_id
          LEFT JOIN resort_app.users u ON u.id = b.discount_by_user_id
         WHERE b.resort_id = :r AND b.discount_amount > 0 AND b.status::text <> 'EXPIRED'
           AND b.created_at::date BETWEEN :s AND :e ORDER BY b.created_at"""), p).all()
    return _out(code, p, ["Booked", "Booking", "Status", "Discount", "Code", "Given by", "Reason", "Discount amount",
                          "Booking total"], rows,
                {"discount": sum((r[7] for r in rows), Decimal(0)), "bookings": len(rows)})


P2 = {"occupancy-revenue": occupancy_revenue, "enquiry-conversion": enquiry_conversion,
      "cancellations-by-tier": cancellations_by_tier, "reconciliation": reconciliation_items, "discounts": discounts_given}
