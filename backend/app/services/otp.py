"""Mobile verification by one-time password (A5.5, A5.10, B8.8, B8.11 /auth/otp/*).

D-16 (decided 28 Nov 2026): guests do not have login accounts. A verified OTP gives the
guest a short-lived signed session token that is valid only for booking endpoints.

* The code is never stored; only an HMAC of challenge id + code.
* Each challenge allows a configured number of attempts and expires after a configured time.
* Requests are limited per mobile number and per network address (A5.10). The limits are
  counted in the database (the spec's Redis limits are advisory; the database is authoritative).
"""
from __future__ import annotations

import hashlib
import json
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import Resort
from app.models_booking import Customer, OtpChallenge
from app.services import sms
from app.services.config_service import effective_config

log = logging.getLogger("otp")
TOKEN_TYPE = "guest_otp"
ISSUER = "lakshmi-resort-api"


def normalise_mobile(raw: str) -> str:
    s = re.sub(r"[\s\-().]", "", raw or "")
    if re.fullmatch(r"[6-9]\d{9}", s):
        return "+91" + s
    if re.fullmatch(r"0[6-9]\d{9}", s):
        return "+91" + s[1:]
    if re.fullmatch(r"91[6-9]\d{9}", s):
        return "+" + s
    if re.fullmatch(r"\+[1-9]\d{7,14}", s):
        return s
    raise HTTPException(422, "Enter a valid mobile number, for example 98765 43210 or +91 98765 43210")


def _hash(challenge_id: int, code: str) -> str:
    return hmac.new(settings.otp_hmac_secret.encode(), f"{challenge_id}:{code}".encode(), hashlib.sha256).hexdigest()


def _send(db: Session, resort: Resort, ch: OtpChallenge, code: str, minutes: int) -> sms.SmsResult:
    """Send the code (by SMS, or by WhatsApp when OTP_CHANNEL=whatsapp) and record the message in the
    notification outbox (without the code)."""
    if ch.delivery_channel == "WHATSAPP":
        from app.services import messaging
        wa = messaging.whatsapp_sender()
        try:
            msg_id = wa.send_auth_code(ch.mobile_e164, settings.whatsapp_otp_template, code,
                                       settings.whatsapp_otp_language)
        except Exception as exc:  # pragma: no cover - depends on Meta
            log.warning("WhatsApp OTP to %s failed: %s", sms.mask(ch.mobile_e164), exc)
            raise HTTPException(502, "We could not send the code on WhatsApp. Check that this number uses "
                                     "WhatsApp and try again.") from exc
        result = sms.SmsResult(provider=wa.name, message_id=msg_id, delivered=wa.name == "meta")
        template = settings.whatsapp_otp_template
    else:
        text_ = (f"{resort.name}: your booking verification code is {code}. "
                 f"It is valid for {minutes} minutes. Do not share it with anyone.")
        result = sms.provider().send(ch.mobile_e164, text_)
        template = "OTP_CODE"
    db.execute(sa_text(
        "INSERT INTO resort_app.notifications (resort_id, event_code, channel, dedupe_key, payload, status, "
        "attempts, provider_message_id, sent_at) VALUES (:r, 'OTP_CODE', :c, :k, CAST(:p AS jsonb), 'SENT', 1, "
        ":m, now())"),
        {"r": resort.id, "c": ch.delivery_channel, "k": f"otp:{ch.id}:{ch.delivery_channel}", "m": result.message_id,
         "p": json.dumps({"to": sms.mask(ch.mobile_e164), "provider": result.provider, "template": template,
                          "valid_minutes": minutes, "delivered_to_phone": result.delivered})})
    return result


def request_otp(db: Session, resort: Resort, mobile_raw: str, ip: str | None) -> dict:
    mobile = normalise_mobile(mobile_raw)
    cfg = effective_config(db, resort.id)
    hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    by_mobile = db.scalar(select(func.count()).select_from(OtpChallenge).where(
        OtpChallenge.resort_id == resort.id, OtpChallenge.mobile_e164 == mobile, OtpChallenge.created_at > hour_ago))
    if by_mobile >= cfg.otp_requests_per_mobile_per_hour:
        raise HTTPException(429, "Too many codes requested for this number. Please try again later.")
    if ip:
        by_ip = db.scalar(select(func.count()).select_from(OtpChallenge).where(
            OtpChallenge.requested_ip == ip, OtpChallenge.created_at > hour_ago))
        if by_ip >= cfg.otp_requests_per_ip_per_hour:
            raise HTTPException(429, "Too many codes requested from this network. Please try again later.")
    now = datetime.now(timezone.utc)
    channel = "WHATSAPP" if settings.otp_channel.strip().lower() == "whatsapp" else "SMS"
    ch = OtpChallenge(resort_id=resort.id, mobile_e164=mobile, code_hash="pending", delivery_channel=channel,
                      requested_ip=ip, attempts=0, max_attempts=cfg.otp_max_attempts,
                      expires_at=now + timedelta(minutes=cfg.otp_validity_minutes), created_at=now)
    db.add(ch)
    db.flush()
    code = f"{secrets.randbelow(1_000_000):06d}"
    ch.code_hash = _hash(ch.id, code)
    sent = _send(db, resort, ch, code, cfg.otp_validity_minutes)
    out = {"mobile": mobile, "expires_at": ch.expires_at, "valid_minutes": cfg.otp_validity_minutes,
           "max_attempts": ch.max_attempts,
           "delivery": {"channel": channel, "provider": sent.provider, "message_id": sent.message_id,
                        "delivered_to_phone": sent.delivered}}
    if settings.otp_dev_echo:
        out["dev_code"] = code  # test environments only (see settings.otp_dev_echo)
    return out


def verify_otp(db: Session, resort: Resort, mobile_raw: str, code: str) -> dict:
    mobile = normalise_mobile(mobile_raw)
    now = datetime.now(timezone.utc)
    ch = db.scalar(select(OtpChallenge).where(
        OtpChallenge.resort_id == resort.id, OtpChallenge.mobile_e164 == mobile,
        OtpChallenge.verified_at.is_(None)).order_by(OtpChallenge.id.desc()).limit(1).with_for_update().execution_options(populate_existing=True))
    if ch is None or ch.expires_at <= now:
        raise HTTPException(400, "The code has expired. Request a new code.")
    if ch.attempts >= ch.max_attempts:
        raise HTTPException(429, "Too many wrong codes. Request a new code.")
    ch.attempts += 1
    if not hmac.compare_digest(ch.code_hash, _hash(ch.id, (code or "").strip())):
        db.flush()
        left = ch.max_attempts - ch.attempts
        # Commit the attempt count even though the request fails.
        db.commit()
        raise HTTPException(400, f"The code is not correct. {left} attempt(s) left.")
    ch.verified_at = now
    cust = db.scalar(select(Customer).where(Customer.resort_id == resort.id, Customer.mobile_e164 == mobile))
    if cust is None:
        cust = Customer(resort_id=resort.id, full_name="Guest", mobile_e164=mobile, created_at=now, updated_at=now)
        db.add(cust)
    cust.mobile_verified_at, cust.updated_at = now, now
    db.flush()
    exp = now + timedelta(minutes=settings.guest_token_minutes)
    token = jwt.encode({"iss": ISSUER, "typ": TOKEN_TYPE, "sub": str(cust.id), "mobile": mobile,
                        "resort": resort.id, "iat": int(now.timestamp()), "exp": int(exp.timestamp())},
                       settings.guest_token_secret, algorithm="HS256")
    return {"guest_token": token, "expires_at": exp, "mobile": mobile, "customer_id": cust.id,
            "full_name": None if cust.full_name == "Guest" else cust.full_name}


class GuestSession:
    def __init__(self, customer: Customer):
        self.customer = customer


def get_guest(request: Request, db: Session = Depends(get_db)) -> GuestSession:
    token = request.headers.get("X-Guest-Token", "")
    if not token:
        raise HTTPException(401, "Verify your mobile number first (one-time password)")
    try:
        claims = jwt.decode(token, settings.guest_token_secret, algorithms=["HS256"], issuer=ISSUER,
                            options={"require": ["exp", "sub", "iss"]})
    except jwt.PyJWTError as exc:
        raise HTTPException(401, f"Guest session is not valid: {exc}") from exc
    if claims.get("typ") != TOKEN_TYPE:
        raise HTTPException(401, "Guest session is not valid")
    cust = db.get(Customer, int(claims["sub"]))
    if cust is None or cust.mobile_e164 != claims.get("mobile"):
        raise HTTPException(401, "Guest session is not valid")
    return GuestSession(cust)
