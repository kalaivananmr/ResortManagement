"""Change request of 12 Dec 2026: the WhatsApp booking form (dates on a calendar, adults, children and their ages),
the rules and regulations as a PDF with the booking confirmation, and the bill (invoice PDF) at check-out, after
which the booking shows "bill sent"."""
from __future__ import annotations

from datetime import date, timedelta

from app.services import chatbot, pdfs
from tests.booking_helpers import new_mobile
from tests.pay_helpers import fresh, fresh_whole, scalar, sql
from tests.test_payments import drain_outbox
from tests.test_operations import R, arrive, booked, guests_payload  # noqa: F401 - R is a fixture
from tests.test_whatsapp import conv, wa


def _out(mobile):
    return sql("SELECT m.message_type, m.message_text FROM resort_app.whatsapp_messages m JOIN "
               "resort_app.whatsapp_conversations w ON w.id = m.conversation_id WHERE w.wa_contact_e164 = :m AND "
               "m.direction = 'OUTBOUND' ORDER BY m.id", m=mobile).all()


def _form(client, mobile, **data):
    r = client.post("/api/sim-whatsapp/form", json={"mobile": mobile, "name": "Form Guest", **data})
    assert r.status_code == 200, r.text
    return r.json()["messages"]


def _opt_in(ref):
    sql("INSERT INTO resort_app.customer_consents (customer_id, consent_type, granted, channel) SELECT customer_id, "
        "'WHATSAPP_OPT_IN', TRUE, 'WHATSAPP' FROM resort_app.bookings WHERE booking_reference = :r", r=ref)


# ---------------------------------------------------------------- the booking form

def test_booking_request_gets_the_form_and_the_form_gets_a_quote(client, R):
    s = fresh_whole(2)
    mob = new_mobile()
    wa(client, mob, "I want to book the villa")
    kind, body = _out(mob)[-1]
    assert kind == "flow" and "Booking form" in body and "calendar" in body
    flow = sql("SELECT n.payload->'flow' FROM resort_app.notifications n JOIN resort_app.whatsapp_messages m ON "
               "m.notification_id = n.id JOIN resort_app.whatsapp_conversations w ON w.id = m.conversation_id WHERE "
               "w.wa_contact_e164 = :m AND m.message_type = 'flow' ORDER BY m.id DESC LIMIT 1", m=mob).scalar()
    assert flow["cta"] == "Booking form" and flow["data"]["min_date"] <= s["check_in"] <= flow["data"]["max_date"]

    msgs = _form(client, mob, check_in=s["check_in"], check_out=s["check_out"], adults="2", children="2",
                 child_ages="9, 4")
    inbound = [m for m in msgs if m["direction"] == "INBOUND"][-1]
    assert inbound["message_type"] == "form" and "children 2" in inbound["message_text"]
    assert msgs[-1]["document"] == {"kind": "house_rules", "resort_id": msgs[-1]["document"]["resort_id"]}
    reply = msgs[-2]["message_text"]                       # the quote, then the house rules PDF
    assert "available" in reply and "2 nights" in reply and "2 children (aged 9, 4)" in reply and "Price:" in reply
    e = sql("SELECT e.requested_check_in, e.adults, e.child_ages, e.enquiry_status FROM resort_app.enquiries e JOIN "
            "resort_app.whatsapp_conversations w ON w.enquiry_id = e.id WHERE w.wa_contact_e164 = :m", m=mob).first()
    assert str(e[0]) == s["check_in"] and e[1] == 2 and e[2] == [9, 4] and e[3] == "QUOTED"


def test_form_mistakes_are_explained_and_the_form_comes_back(client, R):
    s = fresh(R, 1)
    mob = new_mobile()
    wa(client, mob, "hi")
    _form(client, mob, check_in=s["check_out"], check_out=s["check_in"], adults="0", children="2", child_ages="5")
    kind, body = _out(mob)[-1]
    assert kind == "flow" and body.startswith("Please correct the booking form")
    assert "check-out date must be after" in body and "number of adults" in body and "age of each child" in body
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    _form(client, mob, check_in=yesterday, check_out=s["check_out"], adults="2", children="1", child_ages="21")
    body = _out(mob)[-1][1]
    assert "has passed" in body and "17 or less" in body
    assert conv(mob).state == "BOT"


def test_form_dates_as_milliseconds_and_typed_details_still_work(client, R):
    today = date(2026, 12, 12)
    assert chatbot._form_date("2027-01-24", today) == date(2027, 1, 24)
    assert chatbot._form_date("1800000000000", today) == date(2027, 1, 15)      # 15 Jan 2027 in India
    assert chatbot._form_date("next week", today) is None
    s = fresh_whole(1)
    mob = new_mobile()
    wa(client, mob, f"{s['check_in']} to {s['check_out']} for 2 adults")       # everything typed: no form needed
    assert _out(mob)[-2][0] == "text" and "available" in _out(mob)[-2][1] and _out(mob)[-1][0] == "document"


# ---------------------------------------------------------------- rules PDF with the confirmation

def test_rules_and_regulations_pdf_goes_with_the_confirmation(client, h, R):
    from tests.test_whatsapp import _booked
    ref, _ = _booked(client, R, opt_in=True)
    row = sql("SELECT status, payload FROM resort_app.notifications WHERE event_code = 'BOOKING_RULES' AND booking_id = "
              "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=ref).first()
    assert row.status == "PENDING" and row.payload["document"]["kind"] == "rules"
    assert row.payload["template_name"] == "booking_rules_v1" and ref in row.payload["body"]
    drain_outbox()
    sent = sql("SELECT n.status, m.message_type, m.template_name FROM resort_app.notifications n JOIN "
               "resort_app.whatsapp_messages m ON m.notification_id = n.id WHERE n.event_code = 'BOOKING_RULES' AND "
               "n.booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=ref).first()
    assert tuple(sent) == ("SENT", "document", "booking_rules_v1")
    pdf, name = pdfs.build(_db(), row.payload["document"])
    assert pdf.startswith(b"%PDF") and len(pdf) > 1500 and name == f"Rules-{ref}.pdf"


def _db():
    from app.db import SessionLocal
    return SessionLocal()


# ---------------------------------------------------------------- bill PDF at check-out

def test_check_out_sends_the_bill_and_marks_it_sent(client, h, R):
    ref = booked(client, R)
    _opt_in(ref)
    arrive(ref)
    ci = client.post(f"/api/staff/bookings/{ref}/check-in", headers=h["frontdesk1"],
                     json={"guests": guests_payload(client, h, ref)})
    assert ci.status_code == 200, ci.text
    out = client.post(f"/api/staff/bookings/{ref}/check-out", headers=h["frontdesk1"], json={})
    assert out.status_code == 200, out.text
    assert out.json()["invoice"] and out.json()["bill_queued"] is True
    bill = sql("SELECT status, payload FROM resort_app.notifications WHERE event_code = 'STAY_BILL' AND booking_id = "
               "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=ref).first()
    assert bill.payload["document"]["kind"] == "invoice" and out.json()["invoice"] in bill.payload["body"]
    assert scalar("SELECT bill_sent_at FROM resort_app.bookings WHERE booking_reference = :r", r=ref) is None
    drain_outbox()
    assert scalar("SELECT bill_sent_at FROM resort_app.bookings WHERE booking_reference = :r", r=ref) is not None
    view = client.get(f"/api/staff/bookings/{ref}", headers=h["frontdesk1"]).json()
    assert view["bill_sent_at"]
    pdf, name = pdfs.build(_db(), bill.payload["document"])
    assert pdf.startswith(b"%PDF") and name.startswith("Invoice-")

    # The phone (simulator) opens the PDF only with the token the thread gives.
    mobile = bill.payload["to"]
    doc = [m for m in client.post("/api/sim-whatsapp/open", json={"mobile": mobile}).json()["messages"]
           if m.get("document") and m["document"]["kind"] == "invoice"][-1]
    assert client.get(f"/api/sim-whatsapp/media/{doc['id']}").status_code == 404
    got = client.get(f"/api/sim-whatsapp/media/{doc['id']}", params={"t": doc["media_token"]})
    assert got.status_code == 200 and got.headers["content-type"] == "application/pdf"

    again = client.post(f"/api/staff/bookings/{ref}/send-bill", headers=h["frontdesk1"])
    assert again.status_code == 200 and again.json()["queued"] is True, again.text
    assert scalar("SELECT count(*) FROM resort_app.notifications WHERE event_code = 'STAY_BILL' AND booking_id = "
                  "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=ref) == 2


def test_no_whatsapp_opt_in_means_the_bill_is_not_marked_sent(client, h, R):
    ref = booked(client, R)
    arrive(ref)
    client.post(f"/api/staff/bookings/{ref}/check-in", headers=h["frontdesk1"],
                json={"guests": guests_payload(client, h, ref)})
    assert client.post(f"/api/staff/bookings/{ref}/check-out", headers=h["frontdesk1"], json={}).status_code == 200
    drain_outbox()
    assert scalar("SELECT status FROM resort_app.notifications WHERE event_code = 'STAY_BILL' AND channel = 'WHATSAPP' "
                  "AND booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r)",
                  r=ref) == "SKIPPED_NO_CONSENT"
    assert scalar("SELECT bill_sent_at FROM resort_app.bookings WHERE booking_reference = :r", r=ref) is None
    r = client.post(f"/api/staff/bookings/{ref}/send-bill", headers=h["frontdesk1"])
    assert r.status_code == 200 and r.json()["queued"] is False and "not agreed" in r.json()["message"]


# ---------------------------------------------------------------- YES after a quote reserves the dates

def test_yes_after_a_quote_reserves_the_dates_and_sends_the_payment_details(client, R):
    s = fresh_whole(2)
    mob = new_mobile()
    wa(client, mob, f"{s['check_in']} to {s['check_out']} for 2 adults", name="Reserve Guest")
    (*_, (qkind, quote), (dkind, dtext)) = _out(mob)
    assert "Reply YES to reserve these dates now" in quote and "house rules (the PDF below)" in quote
    assert dkind == "document" and dtext == "Booking terms and house rules"      # the house rules PDF, not a link
    from app.db import SessionLocal
    with SessionLocal() as db:
        pdf, name = pdfs.build(db, {"kind": "house_rules",
                                    "resort_id": scalar("SELECT id FROM resort_app.resorts LIMIT 1")})
    assert pdf[:5] == b"%PDF-" and name == "House-rules.pdf"
    wa(client, mob, "yes")
    b = sql("SELECT b.booking_reference, b.status::text, b.booking_channel::text, b.customer_mobile_verified, "
            "b.total_amount, u.display_name FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = "
            "b.customer_id LEFT JOIN resort_app.users u ON u.id = b.created_by_user_id WHERE c.mobile_e164 = :m",
            m=mob).first()
    assert b is not None, _out(mob)
    assert b[1] == "PENDING_PAYMENT" and b[2] == "WHATSAPP" and b[3] is True and b[5] == "WhatsApp assistant"
    kind, msg = _out(mob)[-1]
    assert kind in ("image", "text") and msg.startswith(f"Reserved! Booking {b[0]} is held for you until")
    assert "Pay online with this secure link" in msg           # with the UPI QR code too when a UPI ID is set
    link = sql("SELECT status, amount FROM resort_app.payment_links WHERE booking_id = (SELECT id FROM "
               "resort_app.bookings WHERE booking_reference = :r)", r=b[0]).first()
    assert link.status == "CREATED"
    terms = scalar("SELECT count(*) FROM resort_app.booking_terms_acceptance WHERE booking_id = (SELECT id FROM "
                   "resort_app.bookings WHERE booking_reference = :r) AND accepted_by = 'CUSTOMER'", r=b[0])
    assert terms >= 2
    cid = conv(mob).customer_id
    assert scalar("SELECT granted FROM resort_app.customer_consents WHERE customer_id = :c AND consent_type = "
                  "'WHATSAPP_OPT_IN' ORDER BY id DESC LIMIT 1", c=cid) is True
    assert scalar("SELECT enquiry_status FROM resort_app.enquiries WHERE id = :e", e=conv(mob).enquiry_id) == "CONVERTED"

    # A second YES does not book again: it is the usual opt-in reply.
    wa(client, mob, "yes")
    assert "You will now receive booking updates" in _out(mob)[-1][1]
    assert scalar("SELECT count(*) FROM resort_app.bookings b JOIN resort_app.customers c ON c.id = b.customer_id "
                  "WHERE c.mobile_e164 = :m", m=mob) == 1


def test_yes_cannot_reserve_dates_taken_meanwhile(client, R):
    s = fresh_whole(1)
    mob = new_mobile()
    wa(client, mob, f"{s['check_in']} to {s['check_out']} for 2 adults")
    other = new_mobile()
    wa(client, other, f"{s['check_in']} to {s['check_out']} for 2 adults")
    wa(client, other, "book it")
    assert _out(other)[-1][1].startswith("Reserved!")
    wa(client, mob, "YES")
    assert _out(mob)[-1][1].startswith("Sorry, I could not reserve these dates")

