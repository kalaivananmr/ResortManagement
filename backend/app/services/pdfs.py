"""PDF documents sent on WhatsApp (change request of 12 Dec 2026).

- The rules and regulations of a booking: the documents the guest accepted when booking (booking terms, house
  rules, corporate package terms), exactly as accepted, with the booking details on top. Sent with the booking
  confirmation.
- The bill of a stay: the tax invoice (or plain invoice when GST is off) issued at check-out, with the stay
  details, the lines, the taxes and what was paid. Sent when the guest checks out.

The PDFs are made on demand from what the database holds (the accepted text, the invoice's frozen breakdown), so
the same document comes out every time and nothing needs to be stored. fpdf2 is pure Python. The rupee sign
needs a Unicode font: the server image has DejaVu Sans (fonts-dejavu-core); without it "Rs." is printed instead.
"""
from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Resort
from app.models_booking import Booking, Customer
from app.models_payments import Invoice

FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", os.path.join(os.path.dirname(__file__), "..", "fonts"))
DOC_TITLES = {"TERMS": "Booking terms and conditions", "HOUSE_RULES": "House rules",
              "CORPORATE_TERMS": "Corporate package terms", "PRIVACY_NOTICE": "Privacy notice"}
BRAND = (29, 92, 85)


def _font_dir() -> str | None:
    for d in FONT_DIRS:
        if os.path.exists(os.path.join(d, "DejaVuSans.ttf")) and os.path.exists(os.path.join(d, "DejaVuSans-Bold.ttf")):
            return d
    return None


class _Doc(FPDF):
    def __init__(self, resort: Resort, title: str):
        super().__init__(format="A4")
        self.resort, self.doc_title = resort, title
        d = _font_dir()
        if d:
            self.add_font("body", "", os.path.join(d, "DejaVuSans.ttf"))
            self.add_font("body", "B", os.path.join(d, "DejaVuSans-Bold.ttf"))
            self.face, self.unicode = "body", True
        else:
            self.face, self.unicode = "helvetica", False
        self.set_margins(16, 16, 16)
        self.set_auto_page_break(True, 18)
        self.set_title(title)
        self.set_author(resort.name)
        self.set_creator(f"{resort.name} booking management")
        self.add_page()

    def t(self, s: object) -> str:
        """Text the chosen font can print."""
        s = "" if s is None else str(s)
        if self.unicode:
            return s
        s = s.replace("₹", "Rs. ").replace("–", "-").replace("—", "-").replace("’", "'").replace("‘", "'") \
             .replace("“", '"').replace("”", '"').replace("•", "-").replace("…", "...")
        return s.encode("latin-1", "replace").decode("latin-1")

    def header(self):
        self.set_font(self.face, "B", 15)
        self.set_text_color(*BRAND)
        self.cell(0, 8, self.t(self.resort.name), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font(self.face, "", 8.5)
        self.set_text_color(90, 90, 90)
        if self.resort.billing_address:
            self.multi_cell(0, 4.2, self.t(self.resort.billing_address), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(*BRAND)
        self.set_line_width(0.6)
        self.line(self.l_margin, self.get_y() + 1.5, self.w - self.r_margin, self.get_y() + 1.5)
        self.ln(4)
        self.set_text_color(0, 0, 0)

    def footer(self):
        self.set_y(-12)
        self.set_font(self.face, "", 7.5)
        self.set_text_color(120, 120, 120)
        self.cell(0, 5, self.t(f"{self.doc_title} · page {self.page_no()} of {{nb}}"), align="C")

    def heading(self, s: str, size: float = 13):
        self.set_font(self.face, "B", size)
        self.set_text_color(*BRAND)
        self.multi_cell(0, 6.5, self.t(s), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)
        self.ln(1)

    def para(self, s: str, size: float = 9.5, bold: bool = False, h: float = 4.8):
        self.set_font(self.face, "B" if bold else "", size)
        self.multi_cell(0, h, self.t(s), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def pairs(self, rows: list[tuple[str, str]], label_w: float = 42):
        for k, v in rows:
            self.set_font(self.face, "B", 9.5)
            self.cell(label_w, 5.2, self.t(k))
            self.set_font(self.face, "", 9.5)
            self.multi_cell(0, 5.2, self.t(v), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def table(self, head: list[str], rows: list[list[str]], widths: list[float], right: set[int], bold_last=False):
        self.set_font(self.face, "B", 8.5)
        self.set_fill_color(232, 240, 238)
        for i, h in enumerate(head):
            self.cell(widths[i], 6.5, self.t(h), border="B", align="R" if i in right else "L", fill=True)
        self.ln()
        for n, r in enumerate(rows):
            last = bold_last and n == len(rows) - 1
            self.set_font(self.face, "B" if last else "", 8.5)
            if self.get_y() > self.h - 30:
                self.add_page()
            y, x0 = self.get_y(), self.l_margin
            # the description column may wrap; the others are one line
            heights = []
            for i, c in enumerate(r):
                lines = self.multi_cell(widths[i], 5, self.t(c), dry_run=True, output="LINES")
                heights.append(5 * max(1, len(lines)))
            hgt = max(heights)
            for i, c in enumerate(r):
                self.set_xy(x0 + sum(widths[:i]), y)
                self.multi_cell(widths[i], 5, self.t(c), align="R" if i in right else "L")
            self.set_xy(x0, y + hgt)
            self.set_draw_color(220, 220, 220)
            self.set_line_width(0.2)
            self.line(x0, self.get_y(), x0 + sum(widths), self.get_y())
        self.ln(2)


def inr(v: object) -> str:
    d = Decimal(str(v or 0))
    sign = "-" if d < 0 else ""
    d = abs(d).quantize(Decimal("0.01"))
    whole, frac = f"{d:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    body = ",".join(groups + [tail]) if groups else tail
    return f"{sign}₹{body}.{frac}"


def _d(s: object) -> str:
    v = s if isinstance(s, date) else date.fromisoformat(str(s)[:10])
    return v.strftime("%a %d %b %Y")


def _guests(db: Session, b: Booking) -> str:
    ages = db.execute(text("SELECT age_years FROM resort_app.booking_guests WHERE booking_id = :b AND "
                           "guest_type = 'CHILD' ORDER BY id"), {"b": b.id}).scalars().all()
    adults = (b.guest_count or 0) - len(ages)
    s = f"{b.guest_count} ({adults} adult{'s' if adults != 1 else ''}"
    if ages:
        s += f", {len(ages)} child{'ren' if len(ages) > 1 else ''} aged {', '.join(str(a) for a in ages if a is not None)}"
    return s + ")"


def _stay_rows(db: Session, b: Booking, cust: Customer | None) -> list[tuple[str, str]]:
    nights = (b.check_out - b.check_in).days
    rows = [("Booking", b.booking_reference), ("Guest", (cust.full_name if cust else None) or "Guest")]
    if cust and cust.mobile_e164:
        rows.append(("Mobile", cust.mobile_e164))
    if b.package_code == "CORPORATE":
        rows.append(("Date", _d(b.check_in) + " (corporate day outing)"))
    else:
        rows += [("Check-in", _d(b.check_in)), ("Check-out", _d(b.check_out)),
                 ("Nights", f"{nights} night{'s' if nights != 1 else ''}")]
    rows.append(("Guests", _guests(db, b)))
    return rows


def rules_pdf(db: Session, booking_id: int) -> tuple[bytes, str]:
    """The rules and regulations the guest accepted for this booking, with the booking confirmation on top."""
    from app.services.terms_service import current_version, render_for
    b = db.get(Booking, booking_id)
    resort = db.get(Resort, b.resort_id)
    cust = db.get(Customer, b.customer_id)
    docs = db.execute(text(
        "SELECT t.document_type, t.version_label, a.rendered_content FROM resort_app.booking_terms_acceptance a "
        "JOIN resort_app.terms_versions t ON t.id = a.terms_version_id WHERE a.booking_id = :b "
        "AND t.document_type <> 'PRIVACY_NOTICE' ORDER BY CASE t.document_type WHEN 'TERMS' THEN 1 "
        "WHEN 'CORPORATE_TERMS' THEN 2 WHEN 'HOUSE_RULES' THEN 3 ELSE 4 END, a.id"), {"b": b.id}).all()
    if not docs:      # an older booking without a recorded acceptance: the documents in force today
        wanted = ("CORPORATE_TERMS", "HOUSE_RULES") if b.package_code == "CORPORATE" else ("TERMS", "HOUSE_RULES")
        found = []
        for dt in wanted:
            try:
                v = current_version(db, resort.id, dt)
            except Exception:    # noqa: BLE001 - a document type with no version is simply left out
                continue
            found.append((dt, v.version_label, render_for(db, resort, v.content)["rendered"]))
        docs = found
    pdf = _Doc(resort, f"Rules and regulations - booking {b.booking_reference}")
    pdf.heading("Booking confirmation and rules and regulations", 14)
    pdf.pairs(_stay_rows(db, b, cust) + [("Status", b.status.replace("_", " ").title()),
                                         ("Total", inr(b.total_amount)),
                                         ("Paid", inr((b.amount_paid or 0) - (b.amount_refunded or 0))),
                                         ("Balance due", inr(b.amount_due))])
    pdf.ln(3)
    pdf.para("Please read these rules before you arrive. They are the terms you accepted when the booking was made.",
             9, h=4.6)
    for dt, label, content in docs:
        pdf.ln(3)
        pdf.heading(f"{DOC_TITLES.get(dt, dt.title())} (version {label})", 11.5)
        _markdown(pdf, content or "")
    pdf.alias_nb_pages()
    return bytes(pdf.output()), f"Rules-{b.booking_reference}.pdf"


def _markdown(pdf: _Doc, content: str) -> None:
    """The documents are written with simple Markdown: # headings, **bold** lines, *notes*, - lists."""
    import re
    for raw in content.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            pdf.ln(1.5)
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            pdf.ln(1)
            pdf.para(m.group(2).replace("**", ""), 11 if len(m.group(1)) == 1 else 10, bold=True, h=5.4)
            continue
        whole_bold = re.fullmatch(r"\*\*(.+)\*\*:?", line)
        text_ = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        text_ = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", text_)
        if text_.startswith(("- ", "* ")):
            text_ = "•  " + text_[2:]
        pdf.para(text_, 9.5 if whole_bold else 9, bold=bool(whole_bold), h=4.6)


def invoice_pdf(db: Session, invoice_id: int) -> tuple[bytes, str]:
    """The bill of the stay: the invoice issued at check-out, from its frozen breakdown."""
    inv = db.get(Invoice, invoice_id)
    b = db.get(Booking, inv.booking_id)
    resort = db.get(Resort, b.resort_id)
    cust = db.get(Customer, b.customer_id)
    x = inv.tax_breakdown or {}
    sel, buyer = x.get("seller") or {}, x.get("buyer") or {}
    title = x.get("title") or "INVOICE"
    pdf = _Doc(resort, f"{title.title()} {inv.document_number}")
    pdf.heading(title, 15)
    from zoneinfo import ZoneInfo
    issued = (inv.issued_at.astimezone(ZoneInfo(resort.timezone or "Asia/Kolkata")).strftime("%d %b %Y")
              if isinstance(inv.issued_at, datetime) else str(inv.issued_at))
    top = [("Invoice number", inv.document_number), ("Date", issued)]
    if sel.get("gstin"):
        top += [("Seller", sel.get("legal_name") or resort.name), ("GSTIN", sel["gstin"]),
                ("Place of supply", x.get("place_of_supply") or "")]
    top += [("Billed to", buyer.get("name") or (cust.full_name if cust else "") or "Guest")]
    if buyer.get("mobile"):
        top.append(("Mobile", buyer["mobile"]))
    pdf.pairs(top)
    pdf.ln(2)
    pdf.heading("Stay details", 11.5)
    pdf.pairs(_stay_rows(db, b, cust))
    pdf.ln(2)
    lines = x.get("lines") or []
    pdf.heading("Charges", 11.5)
    gst = bool(sel.get("gstin"))
    # 23 Dec 2026: each line at its original amount (before the discount), then the discount, then the subtotal
    head = ["Date", "Description", "SAC", "Qty", "Rate", "Amount", "Tax"] if gst else \
           ["Date", "Item", "Qty", "Rate", "Amount", "Tax"]
    widths = [22, 64, 16, 12, 24, 22, 18] if gst else [24, 78, 14, 24, 24, 14]
    rows = []
    for ln in lines:
        d = date.fromisoformat(ln["date"]).strftime("%d %b") if ln.get("date") else ""
        qty = Decimal(str(ln.get("quantity") or 0)).normalize()
        gross = Decimal(str(ln.get("amount") or 0)) + Decimal(str(ln.get("discount") or 0))
        r = [d, ln.get("description") or "", ln.get("sac") or "", f"{qty:f}", inr(ln.get("rate")),
             inr(gross), inr(ln.get("tax"))]
        rows.append(r if gst else [r[0], r[1], r[3], r[4], r[5], r[6]])
    pdf.table(head, rows, widths, right={3, 4, 5, 6} if gst else {2, 3, 4, 5})
    tot: list[tuple[str, str]] = []
    if Decimal(str(x.get("discount_total") or 0)):
        tot.append(("Discount", "-" + inr(x["discount_total"])))
    tot.append(("Subtotal", inr(x.get("subtotal"))))
    for tx in x.get("taxes") or []:
        tot.append((f"{tx['tax_name']} {Decimal(str(tx['rate'])).normalize():f}% on {inr(tx['taxable'])}",
                    inr(tx["amount"])))
    if Decimal(str(x.get("rounding") or 0)):
        tot.append(("Rounding", inr(x["rounding"])))
    tot.append(("Total", inr(x.get("total"))))
    tot.append(("Paid", inr(x.get("amount_paid"))))
    tot.append(("Balance due", inr(x.get("amount_due"))))
    for k, v in tot:
        strong = k in ("Total", "Balance due")
        pdf.set_font(pdf.face, "B" if strong else "", 9.5)
        pdf.cell(pdf.w - pdf.l_margin - pdf.r_margin - 40, 5.6, pdf.t(k), align="R")
        pdf.cell(40, 5.6, pdf.t(v), align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)
    if gst:
        pdf.para(f"SAC {x.get('sac') or ''} accommodation services. Reverse charge: {x.get('reverse_charge') or 'No'}.",
                 8)
    pdf.para("This is a computer-generated invoice and needs no signature. Thank you for staying with us.", 8)
    pdf.alias_nb_pages()
    return bytes(pdf.output()), f"Invoice-{inv.document_number.replace('/', '-')}.pdf"


def latest_invoice(db: Session, booking_id: int) -> Invoice | None:
    return db.scalar(select(Invoice).where(Invoice.booking_id == booking_id, Invoice.document_type == "INVOICE")
                     .order_by(Invoice.id.desc()).limit(1))


def house_rules_pdf(db: Session, resort_id: int) -> tuple[bytes, str]:
    """12 Dec 2026: the booking terms and house rules in force today, sent with a WhatsApp quote (the guest accepts
    them by replying YES), instead of a link to the website."""
    from app.services.terms_service import current_version, render_for
    resort = db.get(Resort, resort_id)
    docs = []
    for dt in ("TERMS", "HOUSE_RULES"):
        try:
            v = current_version(db, resort.id, dt)
        except Exception:    # noqa: BLE001 - a document type with no version is simply left out
            continue
        docs.append((dt, v.version_label, render_for(db, resort, v.content)["rendered"]))
    pdf = _Doc(resort, "Booking terms and house rules")
    pdf.heading("Booking terms and house rules", 14)
    pdf.para("These are the terms you accept when you reserve. Please read them before you reply YES.", 9, h=4.6)
    for dt, label, content in docs:
        pdf.ln(3)
        pdf.heading(f"{DOC_TITLES.get(dt, dt.title())} (version {label})", 11.5)
        _markdown(pdf, content or "")
    pdf.alias_nb_pages()
    return bytes(pdf.output()), "House-rules.pdf"


def build(db: Session, doc: dict) -> tuple[bytes, str]:
    """The PDF a WhatsApp document message carries: {"kind": "rules", "booking_id": ..} or {"kind": "invoice",
    "invoice_id": ..}."""
    if doc.get("kind") == "rules":
        return rules_pdf(db, int(doc["booking_id"]))
    if doc.get("kind") == "invoice":
        return invoice_pdf(db, int(doc["invoice_id"]))
    if doc.get("kind") == "house_rules":
        return house_rules_pdf(db, int(doc["resort_id"]))
    raise ValueError(f"Unknown document {doc!r}")
