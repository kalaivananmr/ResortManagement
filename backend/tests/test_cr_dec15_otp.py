"""Change request of 15 Dec 2026 (release 1.10.0): the guest's one-time password by WhatsApp.

With OTP_CHANNEL=whatsapp the code goes by the approved Meta AUTHENTICATION template (copy-code button) from the
resort's WhatsApp number; the default stays SMS. The code is still never stored and the outbox row has no code."""
from sqlalchemy import text

from app.config import settings
from app.services import messaging
from tests.booking_helpers import new_mobile


def test_otp_by_whatsapp_uses_the_authentication_template(client, migrator_engine, monkeypatch):
    sent = []

    def fake_send_auth_code(self, to, template, code, language="en"):
        sent.append((to, template, code, language))
        return "wamid.TESTOTP"

    monkeypatch.setattr(settings, "otp_channel", "whatsapp")
    monkeypatch.setattr(settings, "whatsapp_otp_template", "otp_code_v1")
    monkeypatch.setattr(messaging.WhatsAppSimulator, "send_auth_code", fake_send_auth_code)
    m = new_mobile()
    r = client.post("/api/auth/otp/request", json={"mobile": m})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["delivery"]["channel"] == "WHATSAPP" and body["delivery"]["message_id"] == "wamid.TESTOTP"
    assert sent and sent[0][0] == m and sent[0][1] == "otp_code_v1" and sent[0][2] == body["dev_code"]
    with migrator_engine.connect() as c:
        ch = c.execute(text("SELECT delivery_channel FROM resort_app.otp_challenges WHERE mobile_e164 = :m"),
                       {"m": m}).scalar()
        row = c.execute(text("SELECT channel, payload::text FROM resort_app.notifications WHERE event_code = 'OTP_CODE' "
                             "AND provider_message_id = 'wamid.TESTOTP'")).first()
    assert ch == "WHATSAPP"
    assert row.channel == "WHATSAPP" and body["dev_code"] not in row[1]
    v = client.post("/api/auth/otp/verify", json={"mobile": m, "code": body["dev_code"]})
    assert v.status_code == 200 and v.json()["guest_token"]


def test_otp_stays_on_sms_by_default(client):
    r = client.post("/api/auth/otp/request", json={"mobile": new_mobile()})
    assert r.status_code == 200 and r.json()["delivery"]["channel"] == "SMS"


def test_whatsapp_otp_failure_is_reported_not_silent(client, monkeypatch):
    def boom(self, *a, **k):
        raise RuntimeError("not a WhatsApp number")

    monkeypatch.setattr(settings, "otp_channel", "whatsapp")
    monkeypatch.setattr(messaging.WhatsAppSimulator, "send_auth_code", boom)
    r = client.post("/api/auth/otp/request", json={"mobile": new_mobile()})
    assert r.status_code == 502 and "WhatsApp" in r.text
