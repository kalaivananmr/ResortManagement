"""Change request of 12 Dec 2026 (second): a UPI payment made straight to the villa's UPI ID (the QR code) is checked
by the resort, not by the app. When the payment is recorded (the guest's screenshot or UPI reference on WhatsApp, or
staff entering it), the resort's own WhatsApp number (Resort configuration > Property details > Payment check
WhatsApp number) gets the details and the screenshot with two buttons: "Yes, received" and "No, not received".

Yes verifies the payment (the second person of the four-eyes rule is the resort's WhatsApp number): a held booking
is confirmed, villa stay or corporate day outing, and the guest gets the confirmation and the terms and conditions
PDF on WhatsApp. No marks the payment not received and tells the guest. The buttons carry a signature, and only the
configured number may answer, so a forwarded or typed message cannot confirm a booking."""
from __future__ import annotations

import hashlib
import hmac
import logging

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Resort
from app.models_booking import Booking, Customer
from app.models_payments import Payment
from app.services import messaging
from app.services.audit import write_audit
from app.services.otp import normalise_mobile
from app.services.terms_service import fmt_inr

log = logging.getLogger(__name__)
PREFIX = "paychk"


def check_mobile(resort: Resort) -> str | None:
    try:
        return normalise_mobile(resort.payment_check_mobile) if resort.payment_check_mobile else None
    except Exception:   # noqa: BLE001 - a number saved before validation: no payment check message
        return None


def _sig(pay_id: int, decision: str, to: str) -> str:
    return hmac.new(settings.whatsapp_app_secret.encode(), f"{PREFIX}:{pay_id}:{decision}:{to}".encode(),
                    hashlib.sha256).hexdigest()[:20]


def button_id(pay_id: int, decision: str, to: str) -> str:
    return f"{PREFIX}:{pay_id}:{decision}:{_sig(pay_id, decision, to)}"


def approver_user_id(db: Session, resort: Resort) -> int:
    """The user the resort's WhatsApp answers are recorded against (no roles, no sign-in)."""
    db.execute(text("INSERT INTO resort_app.users (resort_id, identity_provider_subject, display_name) VALUES "
                    "(:r, 'system:whatsapp-payment-check', 'Resort WhatsApp (payment check)') ON CONFLICT DO NOTHING"),
               {"r": resort.id})
    return db.execute(text("SELECT id FROM resort_app.users WHERE resort_id = :r AND "
                           "identity_provider_subject = 'system:whatsapp-payment-check'"), {"r": resort.id}).scalar()


def _what(b: Booking) -> str:
    if b.package_code == "CORPORATE":
        return f"Corporate day outing on {b.check_in:%d %b %Y}"
    return f"Villa stay {b.check_in:%d %b} to {b.check_out:%d %b %Y}"


def notify(db: Session, resort: Resort, pay: Payment) -> int | None:
    """Send the "payment received?" message for a UPI payment waiting for verification."""
    to = check_mobile(resort)
    to_check = pay.status == "PENDING" or (pay.status == "SUCCESS" and pay.verified_at is None)   # 20 Dec 2026
    if not to or not pay.is_offline or pay.method != "UPI" or not to_check:
        return None
    b = db.get(Booking, pay.booking_id)
    cust = db.get(Customer, b.customer_id)
    proof = db.execute(text("SELECT id, read_reference, read_amount FROM resort_app.payment_proofs WHERE payment_id = :p "
                            "ORDER BY id DESC LIMIT 1"), {"p": pay.id}).first()
    who = db.execute(text("SELECT display_name FROM resort_app.users WHERE id = :u"),
                     {"u": pay.recorded_by_user_id}).scalar()
    upi = ", ".join(u["upi_id"] for u in (resort.upi_ids or [])) or "the resort's UPI ID"
    lines = [f"Payment check - {resort.name}",
             f"Booking {b.booking_reference}: {cust.full_name or 'Guest'} ({cust.mobile_e164})",
             _what(b),
             f"Amount: {fmt_inr(pay.amount)} by UPI ({pay.payment_kind.lower()}) to {upi}",
             f"UPI reference: {pay.offline_reference}" if pay.offline_reference
             else "UPI reference: not given - please check the screenshot"]
    if proof and proof.read_amount is not None and proof.read_amount != pay.amount:
        lines.append(f"Note: the screenshot seems to show {fmt_inr(proof.read_amount)}")
    lines += [f"Sent by: {who}", "", "Has this amount reached the bank account?"]
    key = f"paycheck:{pay.id}:{proof.id if proof else 0}:{pay.offline_reference or ''}"
    return messaging.queue(
        db, resort_id=resort.id, booking_id=b.id, event_code="PAYMENT_CHECK", channel="WHATSAPP", to=to,
        body="\n".join(lines), dedupe_key=key,
        extra={"buttons": [{"id": button_id(pay.id, "Y", to), "title": "Yes, received"},
                           {"id": button_id(pay.id, "N", to), "title": "No, not received"}],
               "proof_id": proof.id if proof else None, "payment_id": pay.id})


def is_answer(payload: str | None) -> bool:
    return bool(payload) and payload.startswith(PREFIX + ":")


def answer(db: Session, resort: Resort, from_mobile: str, payload: str) -> str:
    """The resort's WhatsApp tapped Yes or No. Returns the reply for that number."""
    from app.services import payments
    try:
        _, pid, decision, sig = payload.split(":")
        pay_id = int(pid)
    except ValueError:
        return "This button is not valid."
    to = check_mobile(resort)
    if not to or from_mobile != to or decision not in ("Y", "N") or \
            not hmac.compare_digest(sig, _sig(pay_id, decision, to)):
        write_audit(db, resort_id=resort.id, actor_user_id=None, entity_name="payments", entity_id=pay_id,
                    action="PAYMENT_CHECK_REFUSED", before=None, after={"from": from_mobile})
        return "Only the resort's payment check number can answer this."
    pay = db.scalar(select(Payment).where(Payment.id == pay_id).with_for_update())
    if pay is None:
        return "This payment was not found."
    b = db.get(Booking, pay.booking_id)
    if pay.status != "PENDING" and not (pay.status == "SUCCESS" and pay.verified_at is None):
        state = {"SUCCESS": "verified (received)", "FAILED": "marked not received"}.get(pay.status, pay.status.lower())
        return f"The payment of {fmt_inr(pay.amount)} for booking {b.booking_reference} was already {state}."
    actor = approver_user_id(db, resort)
    approve = decision == "Y"
    sp = db.begin_nested()
    try:
        payments.verify_offline(db, resort, pay, actor, approve,
                                None if approve else "Not received in the bank account (resort's WhatsApp)")
        sp.commit()
    except HTTPException as e:
        sp.rollback()
        return f"Could not record this for booking {b.booking_reference}: {e.detail}. Please use the staff app."
    db.refresh(b)
    write_audit(db, resort_id=resort.id, actor_user_id=actor, entity_name="payments", entity_id=pay.id,
                action="PAYMENT_CHECK_ANSWERED", before=None, after={"from": from_mobile, "received": approve})
    cust = db.get(Customer, b.customer_id)
    if not approve:
        payments._notify(
            db, b, "PAYMENT_NOT_RECEIVED",
            f"{resort.name}: we could not find your payment of {fmt_inr(pay.amount)}"
            f"{' (UPI reference ' + pay.offline_reference + ')' if pay.offline_reference else ''} for booking "
            f"{b.booking_reference} in our bank account. Please check the payment in your UPI app and send the "
            f"screenshot again, or reply STAFF to talk to our team.",
            f"Payment not received - booking {b.booking_reference}", f"NOT_RECEIVED:{pay.id}")
        return f"Marked not received: booking {b.booking_reference} ({fmt_inr(pay.amount)}). {cust.full_name or 'The guest'} has been told."
    if b.status == "CONFIRMED" and pay.payment_kind in ("ADVANCE", "FULL"):
        return (f"Thank you. Booking {b.booking_reference} is confirmed: {_what(b)}. The confirmation and the "
                f"terms and conditions PDF have been sent to {cust.full_name or 'the guest'}.")
    return (f"Thank you. {fmt_inr(pay.amount)} recorded for booking {b.booking_reference}; the receipt has been sent. "
            f"Still due: {fmt_inr(b.amount_due)}.")
