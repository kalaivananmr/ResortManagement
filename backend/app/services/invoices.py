"""Tax invoices and credit notes (A6.6, B6.12.8). D-27 (decided 28 Nov 2026): the invoice is issued
at check-out only; duplicates/reprints are possible; GSTIN and legal name are administrator
settings.

* Numbers come from `invoice_sequences` in the same transaction as the insert (UPDATE ...
  RETURNING), so they are sequential per financial year with no gaps (DB-027).
* Format: PREFIX/YY-YY/NNNNNN for invoices and PREFIXC/YY-YY/NNNNNN for credit notes; at most
  16 characters, as GST rules allow.
* Issued documents are never edited (the runtime role may only move the print counter).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import Booking, BookingPriceLine, Customer
from app.models_payments import Invoice, Refund
from app.services.audit import write_audit
from app.services.config_service import resort_today
from app.services import stay as stay_dates
from app.services.pricing import money

SAC_ACCOMMODATION = "996311"


def financial_year(d: date) -> tuple[str, str]:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}", f"{start % 100:02d}-{(start + 1) % 100:02d}"


def _next_number(db: Session, resort_id: int, fy: str, doc_type: str) -> int:
    db.execute(text("INSERT INTO resort_app.invoice_sequences (resort_id, financial_year, document_type) "
                    "VALUES (:r, :f, :t) ON CONFLICT DO NOTHING"), {"r": resort_id, "f": fy, "t": doc_type})
    return db.execute(text("UPDATE resort_app.invoice_sequences SET next_number = next_number + 1 "
                           "WHERE resort_id = :r AND financial_year = :f AND document_type = :t "
                           "RETURNING next_number - 1"), {"r": resort_id, "f": fy, "t": doc_type}).scalar()


def seller(resort: Resort, gst: bool = True) -> dict:
    if not gst:   # 9 Dec 2026: a booking without GST gets a plain invoice; no GSTIN is needed or printed
        return {"legal_name": resort.legal_name or resort.name, "trade_name": resort.name, "gstin": None,
                "address": resort.billing_address or "", "state": resort.state_name, "state_code": None}
    if not (resort.gstin and resort.legal_name and resort.billing_address):
        raise HTTPException(409, "GST details are not set. The administrator must enter the legal name, GSTIN "
                                 "and address (Configuration > Business and GST details)")
    return {"legal_name": resort.legal_name, "trade_name": resort.name, "gstin": resort.gstin,
            "address": resort.billing_address, "state": resort.state_name, "state_code": resort.gstin[:2]}


def issue_invoice(db: Session, resort: Resort, booking: Booking, actor: int) -> Invoice:
    if booking.status not in ("CONFIRMED", "CHECKED_IN", "CHECKED_OUT"):
        raise HTTPException(409, f"An invoice cannot be issued for a {booking.status} booking")
    today = resort_today(db, resort.id)
    # 23 Dec 2026: a corporate day outing ends the same day, so its invoice is available on the outing day
    if today < stay_dates.last_day(booking) and booking.status != "CHECKED_OUT":
        raise HTTPException(409, f"The tax invoice is issued at check-out (D-27): available from "
                                 f"{stay_dates.last_day(booking):%d %b %Y}")
    existing = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id, Invoice.document_type == "INVOICE"))
    if existing:
        raise HTTPException(409, f"Invoice {existing.document_number} already exists; print a duplicate instead")
    gst = bool(booking.tax_amount)   # GST switched off when the booking was priced: no tax on it
    sel = seller(resort, gst)
    cust = db.get(Customer, booking.customer_id)
    from app.models_booking import current_lines_filter
    lines = db.scalars(select(BookingPriceLine).where(current_lines_filter(booking.id))
                       .order_by(BookingPriceLine.service_date, BookingPriceLine.id)).all()
    taxes: dict[tuple, dict] = defaultdict(lambda: {"taxable": Decimal(0), "amount": Decimal(0)})
    for ln in lines:
        for d in ln.tax_detail or []:
            k = (d["tax_name"], Decimal(str(d["rate"])))
            taxes[k]["taxable"] += ln.line_total
            taxes[k]["amount"] += Decimal(str(d["amount"]))
    fy, fy_short = financial_year(today)
    number = f"{resort.invoice_prefix}/{fy_short}/{_next_number(db, resort.id, fy, 'INVOICE'):06d}"
    breakdown = {
        "title": "TAX INVOICE" if gst else "INVOICE", "seller": sel, "place_of_supply": sel["state"],
        "buyer": {"name": cust.full_name, "mobile": cust.mobile_e164, "email": cust.email, "gstin": None},
        "reverse_charge": "No", "sac": SAC_ACCOMMODATION, "financial_year": fy,
        "stay": {"reference": booking.booking_reference, "check_in": str(booking.check_in),
                 "check_out": str(stay_dates.last_day(booking)), "nights": stay_dates.nights(booking),
                 "guests": booking.guest_count, "package": booking.package_code},
        "lines": [{"date": str(ln.service_date), "description": ln.description,
                   "sac": "996331" if ln.line_type == "FOOD" else SAC_ACCOMMODATION,
                   "quantity": str(ln.quantity), "rate": str(ln.unit_amount), "discount": str(ln.discount_amount or 0),
                   "amount": str(ln.line_total), "tax": str(ln.tax_amount)} for ln in lines],
        "discount_total": str(booking.discount_amount or 0),   # D-34: taxable values are after the discount
        "taxes": [{"tax_name": k[0], "rate": str(k[1]), "taxable": str(v["taxable"]), "amount": str(money(v["amount"]))}
                  for k, v in sorted(taxes.items())],
        "subtotal": str(booking.subtotal_amount), "tax_total": str(booking.tax_amount),
        "rounding": str(booking.rounding_adjustment), "total": str(booking.total_amount),
        "amount_paid": str(booking.amount_paid - booking.amount_refunded), "amount_due": str(booking.amount_due),
        "payment_state": booking.payment_state,
    }
    inv = Invoice(booking_id=booking.id, document_type="INVOICE", document_number=number,
                  taxable_amount=booking.subtotal_amount, tax_amount=booking.tax_amount,
                  total_amount=booking.total_amount, tax_breakdown=breakdown, issued_at=datetime.now(timezone.utc),
                  printed_count=0)
    db.add(inv)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="invoices", entity_id=inv.id,
                action="ISSUE", before=None, after={"number": number, "booking": booking.booking_reference,
                                                    "total": booking.total_amount})
    return inv


def credit_note_for_refund(db: Session, resort: Resort, booking: Booking, refund: Refund) -> Invoice | None:
    """A refund after the stay was invoiced produces a credit note linked to the invoice (DB-028)."""
    inv = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id, Invoice.document_type == "INVOICE"))
    if inv is None or db.scalar(select(Invoice).where(Invoice.refund_id == refund.id)):
        return None
    tax = money(refund.amount * inv.tax_amount / inv.total_amount) if inv.total_amount else Decimal(0)
    fy, fy_short = financial_year(resort_today(db, resort.id))
    number = f"{resort.invoice_prefix}C/{fy_short}/{_next_number(db, resort.id, fy, 'CREDIT_NOTE'):06d}"
    cn = Invoice(booking_id=booking.id, document_type="CREDIT_NOTE", document_number=number,
                 original_invoice_id=inv.id, refund_id=refund.id, taxable_amount=refund.amount - tax, tax_amount=tax,
                 total_amount=refund.amount, issued_at=datetime.now(timezone.utc), printed_count=0,
                 tax_breakdown={"title": "CREDIT NOTE", "seller": inv.tax_breakdown["seller"],
                                "buyer": inv.tax_breakdown["buyer"], "original_invoice": inv.document_number,
                                "original_invoice_date": inv.issued_at.date().isoformat(),
                                "reason": refund.reason, "financial_year": fy,
                                "stay": inv.tax_breakdown["stay"]})
    db.add(cn)
    db.flush()
    write_audit(db, resort_id=resort.id, actor_user_id=None, entity_name="invoices", entity_id=cn.id,
                action="CREDIT_NOTE", before=None, after={"number": number, "invoice": inv.document_number,
                                                          "amount": refund.amount})
    return cn


def print_document(db: Session, resort: Resort, inv: Invoice, actor: int) -> dict:
    """D-27: reprints are possible; every print after the first is marked DUPLICATE."""
    inv.printed_count += 1
    label = "ORIGINAL FOR RECIPIENT" if inv.printed_count == 1 else "DUPLICATE"
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="invoices", entity_id=inv.id,
                action="PRINT", before=None, after={"copy": label, "print_number": inv.printed_count})
    return {**document_view(inv), "copy_label": label, "print_number": inv.printed_count}


def document_view(inv: Invoice) -> dict:
    return {"id": inv.id, "type": inv.document_type, "number": inv.document_number, "issued_at": inv.issued_at,
            "taxable_amount": inv.taxable_amount, "tax_amount": inv.tax_amount, "total_amount": inv.total_amount,
            "original_invoice_id": inv.original_invoice_id, "printed_count": inv.printed_count,
            "details": inv.tax_breakdown}


def for_booking(db: Session, booking: Booking) -> list[dict]:
    return [document_view(i) for i in db.scalars(select(Invoice).where(Invoice.booking_id == booking.id)
                                                 .order_by(Invoice.id))]


def send_bill(db: Session, resort: Resort, booking: Booking, inv: Invoice, *, resend: bool = False) -> int | None:
    """12 Dec 2026: the bill of the stay (the invoice as a PDF) with the stay details goes to the guest's WhatsApp
    when the guest checks out. The booking is marked "bill sent" when WhatsApp accepts the message (dispatcher)."""
    from app.services import messaging
    from app.services.payments import template_values
    from app.services.terms_service import fmt_inr
    cust = db.get(Customer, booking.customer_id)
    if not cust or not cust.mobile_e164:
        return None
    nights = (booking.check_out - booking.check_in).days
    stay = (f"{booking.check_in:%d %b %Y}" if booking.package_code == "CORPORATE" else
            f"{booking.check_in:%d %b} to {booking.check_out:%d %b %Y}, {nights} night{'s' if nights != 1 else ''}")
    paid = booking.amount_paid - booking.amount_refunded
    body = (f"{resort.name}: thank you for staying with us. Your bill for booking {booking.booking_reference} "
            f"({stay}, {booking.guest_count} guests): invoice {inv.document_number}, total {fmt_inr(inv.total_amount)}, "
            f"paid {fmt_inr(paid)}" + (f", balance due {fmt_inr(booking.amount_due)}." if booking.amount_due else "."))
    key = f"booking:{booking.id}:BILL:{inv.id}" + (f":{datetime.now(timezone.utc):%Y%m%d%H%M%S%f}" if resend else "")
    return messaging.queue(
        db, resort_id=resort.id, booking_id=booking.id, customer_id=cust.id, event_code="STAY_BILL", channel="WHATSAPP",
        to=cust.mobile_e164, subject=f"Invoice {inv.document_number}", body=body, dedupe_key=key + ":WHATSAPP",
        values=template_values(db, booking, cust),
        extra={"document": {"kind": "invoice", "invoice_id": inv.id, "booking_id": booking.id}})
