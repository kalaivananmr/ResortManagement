"""Automatic payment confirmation without webhooks (client installation of 8 Dec 2026: the server is reachable only
inside the resort's office at https://192.168.1.200, so the gateway's webhooks never arrive).

Every minute the server asks the gateway about open payment links and checkout orders (outgoing calls only) and
records what was paid through the same code as the webhooks: a guest paying a link by UPI from anywhere confirms
the booking without staff action."""
from decimal import Decimal

import pytest

from app.config import settings
from app.main import run_expiry_once, run_payment_poll_once
from app.services import gateway as gw
from app.services import payments
from tests.booking_helpers import new_mobile, room_ids
from tests.pay_helpers import expire_hold, fresh, order_id, pay, scalar, sql, staff_view, start, web_hold


@pytest.fixture(scope="module")
def R(client):
    return room_ids(client)


def staff_booking(client, h, R, **kw):
    body = {**fresh(R), "full_name": "Poll Guest", "mobile": new_mobile(), "email": "poll.guest@example.com",
            "channel": "VOICE", "terms_read_to_guest": True, **kw}
    r = client.post("/api/staff/bookings", json=body, headers=h["reservations1"])
    assert r.status_code == 201, r.text
    b = r.json()
    return b, b["payment_detail"]["links"][0]["url"].rsplit("/", 1)[1]


def test_link_paid_by_upi_without_webhook_is_confirmed_by_the_check(client, h, R):
    b, link_id = staff_booking(client, h, R, payment_option="FULL")
    res = pay(link_id, method="upi", deliver_webhook=False)           # guest pays by UPI; no webhook reaches us
    assert res["status"] == "captured"
    assert staff_view(client, h, b["reference"])["status"] == "PENDING_PAYMENT"

    out = run_payment_poll_once()
    assert out["recorded"] >= 1 and out["errors"] == 0
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "CONFIRMED" and v["payment_detail"]["state"] == "FULLY_PAID"
    assert v["payment_detail"]["links"][0]["status"] == "PAID"
    p = v["payment_detail"]["payments"][0]
    assert p["status"] == "SUCCESS" and p["method"] == "UPI"
    src = scalar("SELECT source FROM resort_app.booking_payment_state_history WHERE booking_id = "
                 "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r) ORDER BY id DESC LIMIT 1",
                 r=b["reference"])
    assert src == "SCHEDULER"
    # The guest is told, exactly as after a webhook.
    assert scalar("SELECT count(*) FROM resort_app.notifications WHERE event_code = 'PAYMENT_RECEIVED' AND booking_id = "
                  "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=b["reference"]) >= 1

    # Checking again changes nothing: one payment, one confirmation.
    run_payment_poll_once()
    assert scalar("SELECT count(*) FROM resort_app.payments WHERE status = 'SUCCESS' AND booking_id = "
                  "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=b["reference"]) == 1
    assert scalar("SELECT count(*) FROM resort_app.booking_status_history WHERE new_status = 'CONFIRMED' AND booking_id = "
                  "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=b["reference"]) == 1


def test_online_checkout_paid_without_webhook_is_confirmed(client, h, R):
    b, token = web_hold(client, fresh(R))
    s = start(client, b["reference"], token)
    pay(order_id(s), deliver_webhook=False)
    run_payment_poll_once()
    assert staff_view(client, h, b["reference"])["status"] == "CONFIRMED"


def test_failed_attempt_then_successful_retry_on_the_same_link(client, h, R):
    b, link_id = staff_booking(client, h, R)
    pay(link_id, fail=True, deliver_webhook=False)                   # first UPI attempt declined
    pay(link_id, deliver_webhook=False)                              # second attempt succeeds
    run_payment_poll_once()
    v = staff_view(client, h, b["reference"])
    assert v["status"] == "CONFIRMED"
    assert [p["status"] for p in v["payment_detail"]["payments"]] == ["SUCCESS"]


def test_link_paid_just_before_it_expired_is_still_recorded(client, h, R):
    """The guest paid seconds before the link expired and the webhook was lost: the expiry job releases the
    dates, then the check finds the payment. Rooms still free -> confirmed (item 12)."""
    b, link_id = staff_booking(client, h, R)
    pay(link_id, deliver_webhook=False)
    sql("UPDATE resort_app.payment_links SET created_at = now() - interval '61 minutes', "
        "expires_at = now() - interval '1 s' WHERE booking_id = "
        "(SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=b["reference"])
    expire_hold(b["reference"])
    run_expiry_once()
    assert staff_view(client, h, b["reference"])["status"] == "EXPIRED"
    run_payment_poll_once()
    assert staff_view(client, h, b["reference"])["status"] == "CONFIRMED"


def test_paid_links_and_old_expired_links_are_not_checked(client, h, R):
    b, link_id = staff_booking(client, h, R)
    pay(link_id)                                                     # webhook arrives: confirmed at once
    sql("UPDATE resort_app.payment_links SET status = 'EXPIRED', created_at = now() - interval '4 hours', expires_at = now() - interval '3 hours' "
        "WHERE booking_id = (SELECT id FROM resort_app.bookings WHERE booking_reference = :r)", r=b["reference"])
    checked = []
    sim = gw.simulator()
    orig = sim.link_payments
    sim.link_payments = lambda lid: checked.append(lid) or orig(lid)
    try:
        run_payment_poll_once()
    finally:
        sim.link_payments = orig
    assert link_id not in checked


def test_gateway_error_is_counted_and_the_next_run_retries(client, h, R, monkeypatch):
    b, link_id = staff_booking(client, h, R)
    pay(link_id, deliver_webhook=False)

    def down(_lid):
        raise gw.GatewayError("Razorpay GET /payment_links: 503")
    monkeypatch.setattr(gw.simulator(), "link_payments", down)
    out = run_payment_poll_once()
    assert out["errors"] >= 1
    assert staff_view(client, h, b["reference"])["status"] == "PENDING_PAYMENT"
    monkeypatch.undo()
    run_payment_poll_once()
    assert staff_view(client, h, b["reference"])["status"] == "CONFIRMED"


# ---------------------------------------------------------------- where the guest lands after paying a link

@pytest.mark.parametrize("site, expected", [
    ("https://192.168.1.200", None),                                   # office-only: unreachable from outside
    ("https://10.0.0.5", None),
    ("http://localhost:5180", "http://localhost:5180/book?ref=X"),      # development
    ("https://book.lakshmiresort.in", "https://book.lakshmiresort.in/book?ref=X"),
])
def test_callback_only_to_an_address_the_guest_can_open(monkeypatch, site, expected):
    monkeypatch.setattr(settings, "public_web_url", site)
    assert payments.public_callback("/book?ref=X") == expected


# ---------------------------------------------------------------- the real Razorpay client (HTTP stubbed)

def razorpay_with(responses: dict, calls: list):
    g = object.__new__(gw.RazorpayGateway)

    def _call(method, path, **kw):
        calls.append((method, path, kw.get("json")))
        return responses[(method, path)]
    g._call = _call
    return g


def test_razorpay_link_without_callback_leaves_it_out():
    from datetime import datetime, timedelta, timezone
    calls = []
    g = razorpay_with({("POST", "/payment_links"): {"id": "plink_1", "short_url": "https://rzp.io/i/x"}}, calls)
    g.create_link(Decimal("1000"), datetime.now(timezone.utc) + timedelta(hours=1), "LR-1", "d", {}, {}, None)
    assert "callback_url" not in calls[0][2] and "callback_method" not in calls[0][2]
    g.create_link(Decimal("1000"), datetime.now(timezone.utc) + timedelta(hours=1), "LR-1", "d", {}, {}, "https://x/b")
    assert calls[1][2]["callback_url"] == "https://x/b"


def test_razorpay_link_and_order_payments_are_read_oldest_first():
    calls = []
    g = razorpay_with({
        ("GET", "/payment_links/plink_1"): {"id": "plink_1", "status": "paid", "payments": [
            {"payment_id": "pay_B", "status": "captured"}, {"payment_id": "pay_A", "status": "failed"}]},
        ("GET", "/payments/pay_A"): {"id": "pay_A", "status": "failed", "amount": 100000, "created_at": 10},
        ("GET", "/payments/pay_B"): {"id": "pay_B", "status": "captured", "amount": 100000, "created_at": 20},
        ("GET", "/orders/order_1/payments"): {"items": [{"id": "pay_D", "created_at": 9}, {"id": "pay_C", "created_at": 5}]},
    }, calls)
    assert [p["id"] for p in g.link_payments("plink_1")] == ["pay_A", "pay_B"]
    assert [p["id"] for p in g.order_payments("order_1")] == ["pay_C", "pay_D"]
