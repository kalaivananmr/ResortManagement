"""Phase 7: WhatsApp and notifications (A12, A16-17, A16-18, B6.12.9, B6.12.10, B8.7, DB-036) with the decisions of
28 Nov 2026: Meta WhatsApp Cloud API (item 11; simulator until the resort's account is connected); the chatbot may
not cancel (D-30); English only, staff hours 10 AM - 6 PM (D-35, admin settings); notifications by WhatsApp and
email (D-36); guests book on the web only, staff complete bookings (D-41)."""
import json
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services import whatsapp
from tests.booking_helpers import guest_token, new_mobile, room_ids
from tests.conftest import editable
from tests.pay_helpers import fresh, order_id, pay, scalar, sql, start
from tests.test_payments import drain_outbox

D = Decimal


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def code_of(R, rid):
    return next(c for c, i in R.items() if i == rid)


def wa(client, mobile, body, name="Test Guest", mid=None, kind="text", sig=None):
    """Send a message as WhatsApp would: a signed Meta-format webhook."""
    m = {"from": mobile.lstrip("+"), "id": mid or f"wamid.T{uuid.uuid4().hex[:16]}", "timestamp": "1", "type": kind}
    if kind == "text":
        m["text"] = {"body": body}
    raw = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "T", "changes": [{"field": "messages",
        "value": {"contacts": [{"wa_id": mobile.lstrip("+"), "profile": {"name": name}}], "messages": [m]}}]}]}).encode()
    return client.post("/api/webhooks/whatsapp", content=raw,
                       headers={"X-Hub-Signature-256": sig or whatsapp.signature(raw), "Content-Type": "application/json"})


def replies(mobile):
    return sql("SELECT m.message_text FROM resort_app.whatsapp_messages m JOIN resort_app.whatsapp_conversations w "
               "ON w.id = m.conversation_id WHERE w.wa_contact_e164 = :m AND m.direction = 'OUTBOUND' "
               "AND m.message_type <> 'document' ORDER BY m.id",      # the text replies (not the PDFs after them)
               m=mobile).scalars().all()


def conv(mobile):
    return sql("SELECT * FROM resort_app.whatsapp_conversations WHERE wa_contact_e164 = :m ORDER BY id DESC LIMIT 1",
               m=mobile).first()


@pytest.fixture
def all_day_staff(client, h, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, staff_hours_start="00:00:00", staff_hours_end="23:59:00"))
    return current_config


def test_webhook_subscription_check_and_signature(client):
    ok = client.get("/api/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token":
                                                      "dev-only-whatsapp-verify-token", "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = client.get("/api/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "x",
                                                       "hub.challenge": "1"})
    assert bad.status_code == 403
    assert wa(client, new_mobile(), "hi", sig="sha256=forged").status_code == 401


def test_a16_17_a16_18_quote_comes_from_the_central_engines(client, R):
    """A12.1: the chatbot captures dates and guests, checks availability and prices with the same engines as the web."""
    s = fresh(R, 2)
    mob = new_mobile()
    room = code_of(R, s["room_ids"][0])
    r = wa(client, mob, f"Is room {room[1]} free from {s['check_in']} to {s['check_out']} for 2 adults?", name="Asha Menon")
    assert r.status_code == 200
    web = client.post("/api/quotes", json=s).json()
    reply = replies(mob)[-1]
    from app.services.terms_service import fmt_inr
    assert f"Room {room[1]} is available" in reply and "(2 nights) for 2 adults" in reply
    assert f"Price: {fmt_inr(D(str(web['total'])))} in total, including GST" in reply      # same engine as the web
    assert f"/book?check_in={s['check_in']}&check_out={s['check_out']}&adults=2&rooms={room}" in reply   # D-41
    e = sql("SELECT e.channel::text, e.enquiry_status, e.quoted_total, e.requested_check_in FROM resort_app.enquiries e "
            "JOIN resort_app.whatsapp_conversations w ON w.enquiry_id = e.id WHERE w.wa_contact_e164 = :m", m=mob).first()
    assert e[0] == "WHATSAPP" and e[1] == "QUOTED" and D(str(e[2])) == D(str(web["total"]))
    assert scalar("SELECT full_name FROM resort_app.customers WHERE mobile_e164 = :m", m=mob) == "Asha Menon"


def test_chatbot_asks_for_missing_details_and_children_ages(client, R):
    s = fresh(R, 1)
    mob = new_mobile()
    # 12 Dec 2026: what is missing is asked with the booking form (test_cr_dec12); typed answers still count
    wa(client, mob, "Do you have rooms available?")
    assert "Booking form" in replies(mob)[-1]
    wa(client, mob, f"{s['check_in']} for 1 night")
    assert "Booking form" in replies(mob)[-1]
    wa(client, mob, "2 adults and 1 child")
    assert "Booking form" in replies(mob)[-1] and "their ages" in replies(mob)[-1]
    wa(client, mob, "the child is 8 years old")
    assert "is available" in replies(mob)[-1] or "are available" in replies(mob)[-1]
    assert "1 child (aged 8)" in replies(mob)[-1]


def test_engine_rules_are_explained_not_invented(client, h, current_config):
    """A stay the engine refuses (beyond the booking window) gets the engine's own reason."""
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, max_advance_booking_days=120))
    far = date.today() + timedelta(days=300)
    mob = new_mobile()
    wa(client, mob, f"{far.isoformat()} to {(far + timedelta(days=1)).isoformat()} 2 adults")
    assert "Sorry, I cannot offer that stay" in replies(mob)[-1] and "120 days" in replies(mob)[-1]


def test_approved_answers_are_maintained_without_a_release(client, h):
    mob = new_mobile()
    wa(client, mob, "What time is check-in?")
    assert "Check-in is from 12:00 noon" in replies(mob)[-1]
    arts = client.get("/api/admin/chatbot/articles", headers=h["admin1"]).json()
    a = next(x for x in arts if x["topic"] == "Pets")
    body = {"topic": "Pets", "keywords": a["keywords"], "approved_answer": "Small pets are welcome in Room 3 only.",
            "is_active": True, "sort_order": a["sort_order"]}
    assert client.put(f"/api/admin/chatbot/articles/{a['id']}", headers=h["admin1"], json=body).status_code == 200
    wa(client, mob, "Can I bring my dog?")
    assert replies(mob)[-1] == "Small pets are welcome in Room 3 only."
    client.put(f"/api/admin/chatbot/articles/{a['id']}", headers=h["admin1"],
               json={**body, "approved_answer": a["approved_answer"]})
    assert client.put(f"/api/admin/chatbot/articles/{a['id']}", headers=h["reservations1"], json=body).status_code == 403


def test_a12_3_approved_answers_may_not_contain_prices(client, h):
    r = client.post("/api/admin/chatbot/articles", headers=h["admin1"], json={
        "topic": "Tariff", "keywords": "tariff", "approved_answer": "Rooms cost ₹4,000 a night."})
    assert r.status_code == 422 and "may not contain prices" in r.text
    r = client.post("/api/admin/chatbot/articles", headers=h["admin1"], json={
        "topic": "Tariff", "keywords": "tariff", "approved_answer": "Rooms cost Rs. 4000 a night."})
    assert r.status_code == 422
    with pytest.raises(Exception, match="chk_answer_has_no_price"):      # the database is the backstop
        sql("INSERT INTO resort_app.chatbot_knowledge_articles (resort_id, topic, approved_answer) "
            "VALUES (1, 'X', 'Only INR 500')")


def test_a12_2_handover_on_request_in_staff_hours(client, all_day_staff):
    mob = new_mobile()
    wa(client, mob, "hello")
    assert "Welcome to Lakshmi Resort" in replies(mob)[-1]
    wa(client, mob, "Can I talk to a real person please")
    c = conv(mob)
    assert c.state == "HANDOVER_PENDING" and c.handover_reason == "HUMAN_REQUESTED"
    assert "will reply here shortly" in replies(mob)[-1]
    n = len(replies(mob))
    wa(client, mob, "Are you there?")
    assert len(replies(mob)) == n                       # with staff now: the bot stays quiet


def test_d35_handover_outside_staff_hours_says_when_staff_are_back(client, h, current_config):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    hour = datetime.now(ZoneInfo("Asia/Kolkata")).hour
    s, e = ("02:00:00", "03:00:00") if hour not in (2,) else ("05:00:00", "06:00:00")
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, staff_hours_start=s, staff_hours_end=e))
    mob = new_mobile()
    wa(client, mob, "I need to speak to the manager")
    assert "Our staff are available" in replies(mob)[-1] and f"{int(s[:2])}:00 AM to {int(e[:2])}:00 AM" in replies(mob)[-1]


def test_d30_chatbot_cannot_cancel_and_hands_over(client, R):
    ref, token = _booked(client, R)
    mob = scalar("SELECT c.mobile_e164 FROM resort_app.customers c JOIN resort_app.bookings b ON b.customer_id = c.id "
                 "WHERE b.booking_reference = :r", r=ref)
    wa(client, mob, f"Please cancel my booking {ref}")
    assert "I cannot cancel or change bookings on WhatsApp." in replies(mob)
    assert conv(mob).handover_reason == "CANCELLATION_REQUEST"
    assert scalar("SELECT status::text FROM resort_app.bookings WHERE booking_reference = :r", r=ref) == "CONFIRMED"


def test_a12_3_no_discount_promises(client):
    mob = new_mobile()
    wa(client, mob, "Can you give me a discount for 3 nights?")
    assert "cannot promise anything" in replies(mob)[0]
    assert conv(mob).handover_reason == "EXCEPTION_REQUEST"


def test_unanswered_twice_goes_to_staff(client):
    mob = new_mobile()
    wa(client, mob, "blue elephants sing")
    assert "did not understand" in replies(mob)[-1] and conv(mob).state == "BOT"
    wa(client, mob, "purple monkeys dance")
    assert conv(mob).state == "HANDOVER_PENDING" and conv(mob).handover_reason == "UNANSWERED"


def test_non_text_and_duplicate_webhooks(client):
    mob = new_mobile()
    wa(client, mob, None, kind="image")
    assert "text messages only" in replies(mob)[-1]
    wa(client, mob, "hi", mid="wamid.DUPLICATE1")
    wa(client, mob, "hi", mid="wamid.DUPLICATE1")                  # Meta retries: stored and answered once
    assert scalar("SELECT count(*) FROM resort_app.whatsapp_messages WHERE provider_message_id = 'wamid.DUPLICATE1'") == 1
    assert len(replies(mob)) == 2


def test_staff_take_reply_window_return_and_close(client, h):
    mob = new_mobile()
    wa(client, mob, "talk to staff")
    cid = conv(mob).id
    inbox = client.get("/api/staff/whatsapp", headers=h["reservations1"], params={"state": "HANDOVER_PENDING"}).json()
    assert any(c["id"] == cid for c in inbox)
    assert client.post(f"/api/staff/whatsapp/{cid}/reply", headers=h["reservations1"],
                       json={"text": "Hi"}).status_code == 409                   # must take it first
    d = client.post(f"/api/staff/whatsapp/{cid}/take", headers=h["reservations1"]).json()
    assert d["state"] == "WITH_STAFF" and d["assigned_to"] and d["assignments"][-1]["assignment_reason"] == "HUMAN_REQUESTED"
    d = client.post(f"/api/staff/whatsapp/{cid}/reply", headers=h["reservations1"],
                    json={"text": "Hello, this is Priya from the resort. How can I help?"}).json()
    staff_msg = [m for m in d["messages"] if m["sender"] == "STAFF"]
    assert staff_msg and staff_msg[-1]["message_text"].startswith("Hello, this is Priya") and staff_msg[-1]["staff"]
    assert client.post(f"/api/staff/whatsapp/{cid}/reply", headers=h["frontdesk1"],
                       json={"text": "Me too"}).status_code == 409                # assigned to someone else
    sql("UPDATE resort_app.whatsapp_conversations SET last_inbound_at = now() - interval '25 hours' WHERE id = :i", i=cid)
    r = client.post(f"/api/staff/whatsapp/{cid}/reply", headers=h["reservations1"], json={"text": "Still there?"})
    assert r.status_code == 409 and "24-hour" in r.text
    d = client.post(f"/api/staff/whatsapp/{cid}/return-to-bot", headers=h["reservations1"]).json()
    assert d["state"] == "BOT" and d["assignments"][-1]["released_at"]
    assert client.post(f"/api/staff/whatsapp/{cid}/close", headers=h["reservations1"]).json()["state"] == "CLOSED"
    wa(client, mob, "hello again")                                   # a new conversation starts
    assert conv(mob).id != cid and conv(mob).state == "BOT"
    assert client.get("/api/staff/whatsapp", headers=h["guest1"]).status_code == 403
    assert scalar("SELECT count(*) FROM resort_app.audit_logs WHERE entity_name = 'whatsapp_conversations' "
                  "AND entity_id = :i", i=str(cid)) >= 3


def _booked(client, R, opt_in=False, email=None):
    s = fresh(R, 1)
    token, mobile = guest_token(client)
    r = client.post("/api/holds", json={**s, "full_name": "Notify Guest", "email": email, "accept_terms": True,
                                        "whatsapp_opt_in": opt_in}, headers={"X-Guest-Token": token})
    assert r.status_code == 201, r.text
    ref = r.json()["reference"]
    pay(order_id(start(client, ref, token, "FULL")))
    return ref, token


def _rows(ref, event):
    return sql("SELECT channel, status, payload, fallback_of_id FROM resort_app.notifications WHERE event_code = :e "
               "AND booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r) ORDER BY id",
               e=event, r=ref).all()


def test_db036_no_opt_in_means_no_whatsapp_and_email_fallback(client, R):
    ref, _ = _booked(client, R, opt_in=False, email="fallback.guest@example.com")
    rows = _rows(ref, "BOOKING_CONFIRMED")
    wa_row = next(r for r in rows if r.channel == "WHATSAPP")
    assert wa_row.status == "SKIPPED_NO_CONSENT"
    mail = next(r for r in rows if r.channel == "EMAIL")
    assert mail.payload["to"] == "fallback.guest@example.com"
    drain_outbox()
    assert _rows(ref, "BOOKING_CONFIRMED")[0].status == "SKIPPED_NO_CONSENT"      # never sent later


def test_opt_in_on_the_web_sends_an_approved_template_outside_the_window(client, R):
    ref, _ = _booked(client, R, opt_in=True)
    wa_row = next(r for r in _rows(ref, "BOOKING_CONFIRMED") if r.channel == "WHATSAPP")
    assert wa_row.status == "PENDING" and wa_row.payload["template_name"] == "booking_confirmed_v1"
    assert wa_row.payload["body"].startswith("Hello Notify,\n") and ref in wa_row.payload["body"]
    drain_outbox()
    row = sql("SELECT n.status, m.template_name, m.message_type FROM resort_app.notifications n JOIN "
              "resort_app.whatsapp_messages m ON m.notification_id = n.id WHERE n.event_code = 'BOOKING_CONFIRMED' AND "
              "n.booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=ref).first()
    assert tuple(row) == ("SENT", "booking_confirmed_v1", "template")


def test_opt_in_and_out_by_whatsapp_reply(client):
    mob = new_mobile()
    wa(client, mob, "YES")
    assert "You will now receive booking updates" in replies(mob)[-1]
    cid = scalar("SELECT customer_id FROM resort_app.whatsapp_conversations WHERE wa_contact_e164 = :m", m=mob)
    assert scalar("SELECT granted FROM resort_app.customer_consents WHERE customer_id = :c ORDER BY id DESC LIMIT 1",
                  c=cid) is True
    wa(client, mob, "STOP")
    assert scalar("SELECT granted FROM resort_app.customer_consents WHERE customer_id = :c ORDER BY id DESC LIMIT 1",
                  c=cid) is False
    assert scalar("SELECT channel::text FROM resort_app.customer_consents WHERE customer_id = :c LIMIT 1", c=cid) == "WHATSAPP"


def test_delivery_receipts_update_the_outbox(client):
    mob = new_mobile()
    wa(client, mob, "hi")
    mid = scalar("SELECT m.provider_message_id FROM resort_app.whatsapp_messages m JOIN resort_app.whatsapp_conversations w "
                 "ON w.id = m.conversation_id WHERE w.wa_contact_e164 = :m AND m.direction = 'OUTBOUND'", m=mob)
    for st in ("delivered", "read", "delivered"):       # out-of-order receipts never move the status back
        raw = whatsapp.sim_status_payload([mid], st)
        client.post("/api/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": whatsapp.signature(raw)})
    assert scalar("SELECT status FROM resort_app.notifications WHERE provider_message_id = :m", m=mid) == "READ"


def test_b6_12_10_templates_are_editable_and_checked(client, h, R):
    ts = client.get("/api/admin/notification-templates", headers=h["admin1"]).json()
    t = next(x for x in ts if x["event_code"] == "BOOKING_CONFIRMED" and x["channel"] == "WHATSAPP")
    bot = next(x for x in ts if x["event_code"] == "BOT_WELCOME")
    put = lambda tid, **b: client.put(f"/api/admin/notification-templates/{tid}", headers=h["admin1"], json=b)  # noqa: E731
    assert put(t["id"], body="Hello {guest_name}, thanks!").status_code == 422                     # {details} needed
    assert put(t["id"], body="Hi {guest_name} {details} {secret}").status_code == 422              # unknown value
    assert put(bot["id"], body="Welcome! Rooms from ₹4,000.").status_code == 422                   # no prices in bot text
    try:
        assert put(t["id"], body="Vanakkam {guest_name}! {details} See you soon.",
                   provider_template_name="booking_confirmed_v2").status_code == 200
        ref, _ = _booked(client, R, opt_in=True)
        row = next(r for r in _rows(ref, "BOOKING_CONFIRMED") if r.channel == "WHATSAPP")
        assert row.payload["body"].startswith("Vanakkam Notify! ") and row.payload["template_name"] == "booking_confirmed_v2"
        assert row.payload["template_params"][0] == "Notify"
    finally:
        put(t["id"], body=t["body"], provider_template_name=t["provider_template_name"])


def test_a12_4_reminders_are_sent_once(client, R):
    from app.auth import get_resort
    from app.db import SessionLocal
    from app.services import reminders
    ref, _ = _booked(client, R, opt_in=True)
    sql("UPDATE resort_app.booking_price_lines SET service_date = (now() AT TIME ZONE 'Asia/Kolkata')::date + 1 WHERE booking_id = "
        "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=ref)
    sql("UPDATE resort_app.bookings SET check_in = (now() AT TIME ZONE 'Asia/Kolkata')::date + 1, check_out = (now() AT TIME ZONE 'Asia/Kolkata')::date + 2 "
        "WHERE booking_reference = :r", r=ref)
    # The food deadline for a stay starting tomorrow is noon today (24 h before the 12:00 check-in); run the job as
    # at 11:00 today so the test does not depend on the time of day it runs.
    from datetime import datetime, time as dtime
    from zoneinfo import ZoneInfo
    at = datetime.combine(datetime.now(ZoneInfo("Asia/Kolkata")).date(), dtime(11, 0), ZoneInfo("Asia/Kolkata"))
    for _ in range(2):
        with SessionLocal() as db:
            reminders.run(db, get_resort(db), now=at)
            db.commit()
    rows = _rows(ref, "PRE_ARRIVAL")
    assert len([r for r in rows if r.channel == "WHATSAPP"]) == 1
    assert "photo ID for every adult" in rows[0].payload["body"] and "Map:" in rows[0].payload["body"]
    assert len([r for r in _rows(ref, "FOOD_REMINDER") if r.channel == "WHATSAPP"]) == 1


def test_chatbot_switched_off_hands_everything_to_staff(client, h, current_config):
    client.put(f"/api/admin/configuration/{current_config['id']}", headers=h["admin1"],
               json=editable(current_config, chatbot_enabled=False))
    mob = new_mobile()
    wa(client, mob, "What time is check-in?")
    assert conv(mob).state == "HANDOVER_PENDING" and "Check-in is from" not in " ".join(replies(mob))


def test_simulator_phone_round_trip(client):
    mob = new_mobile()
    r = client.post("/api/sim-whatsapp/send", json={"mobile": mob, "name": "Sim Guest", "text": "Where are you located?"})
    assert r.status_code == 200
    msgs = r.json()["messages"]
    assert msgs[0]["direction"] == "INBOUND" and "Test Road" in msgs[-1]["message_text"]
    assert msgs[-1]["delivery_status"] == "READ"


@pytest.mark.parametrize("msg,ci,co,adults,ages", [
    ("22 to 24 March, 2 adults and 1 child aged 8", "2027-03-22", "2027-03-24", 2, [8]),
    ("rooms from 22nd mar to 24th mar 2027 for two adults", "2027-03-22", "2027-03-24", 2, []),
    ("March 22 for 3 nights, 4 people", "2027-03-22", None, None, []),
    ("22/03/2027 - 23/03/2027 2 adults 2 kids ages 4 and 9", "2027-03-22", "2027-03-23", 2, [4, 9]),
    ("30 Dec to 2 Jan, 2 adults", "2026-12-30", "2027-01-02", 2, []),
    ("tomorrow, 1 adult", "2026-12-02", None, 1, []),
])
def test_chatbot_understands_common_ways_of_writing_dates_and_guests(msg, ci, co, adults, ages):
    from app.services.chatbot import parse
    p = parse(msg, date(2026, 12, 1))
    assert p.dates[0].isoformat() == ci
    assert (p.dates[1].isoformat() if len(p.dates) > 1 else None) == co
    assert p.adults == adults and p.child_ages == ages
    if "3 nights" in msg:
        assert p.nights == 3 and p.total == 4
