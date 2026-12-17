"""Payment gateway behind an internal interface (A6.9: the gateway can be changed without
changing booking logic). D-40 (decided 28 Nov 2026): Razorpay.

* RazorpayGateway - live/test-mode Razorpay REST API (orders, payment links, refunds, payment
  listing for reconciliation) and webhook / checkout signature checks. Used when
  PAYMENT_GATEWAY=razorpay and the keys are set.
* RazorpaySimulator - used until keys are configured (like the dummy SMS sender). It keeps its
  own orders, links, payments and refunds in memory, shows a test checkout page, and sends
  webhooks in Razorpay's format signed with the webhook secret, so the real webhook handling
  code is exercised. It never moves money.
Amounts cross this interface in rupees (Decimal); Razorpay itself works in paise.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable

import httpx

from app.config import settings

METHODS = {"upi": "UPI", "card": "CARD", "netbanking": "NET_BANKING", "wallet": "WALLET"}


def paise(amount: Decimal) -> int:
    return int((Decimal(amount) * 100).quantize(Decimal(1)))


def rupees(p: int) -> Decimal:
    return (Decimal(p) / 100).quantize(Decimal("0.01"))


def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class GatewayError(Exception):
    pass


class RazorpayGateway:
    name = "razorpay"
    base = "https://api.razorpay.com/v1"

    def __init__(self):
        if not (settings.razorpay_key_id and settings.razorpay_key_secret):
            raise GatewayError("Razorpay keys are not configured")
        self.client = httpx.Client(base_url=self.base, timeout=20,
                                   auth=(settings.razorpay_key_id, settings.razorpay_key_secret))

    def _call(self, method: str, path: str, **kw) -> dict:
        r = self.client.request(method, path, **kw)
        if r.status_code >= 400:
            raise GatewayError(f"Razorpay {method} {path}: {r.status_code} {r.text[:300]}")
        return r.json()

    def create_order(self, amount: Decimal, receipt: str, notes: dict, expires_at: datetime | None) -> dict:
        return self._call("POST", "/orders", json={"amount": paise(amount), "currency": "INR",
                                                   "receipt": receipt[:40], "notes": notes})

    def checkout(self, order_id: str, amount: Decimal, description: str, prefill: dict, return_url: str) -> dict:
        # The browser opens Razorpay Checkout (checkout.js) and posts the signed result to
        # POST /api/payments/razorpay/verify. The webhook confirms it too.
        return {"mode": "razorpay", "key_id": settings.razorpay_key_id, "order_id": order_id,
                "amount": paise(amount), "currency": "INR", "description": description, "prefill": prefill}

    def create_link(self, amount: Decimal, expires_at: datetime, reference_id: str, description: str,
                    customer: dict, notes: dict, callback_url: str) -> dict:
        body = {"amount": paise(amount), "currency": "INR", "accept_partial": False,
                "expire_by": int(expires_at.timestamp()), "reference_id": reference_id[:40],
                "description": description[:2048], "customer": customer,
                "notify": {"sms": False, "email": False}, "reminder_enable": False,   # we send WhatsApp/email
                "notes": notes}
        if callback_url:   # without one, Razorpay shows its own "payment successful" page
            body |= {"callback_url": callback_url, "callback_method": "get"}
        r = self._call("POST", "/payment_links", json=body)
        return {"id": r["id"], "short_url": r["short_url"]}

    def cancel_link(self, link_id: str) -> None:
        self._call("POST", f"/payment_links/{link_id}/cancel")

    def refund(self, provider_payment_id: str, amount: Decimal, idempotency_key: str, notes: dict) -> dict:
        r = self._call("POST", f"/payments/{provider_payment_id}/refund",
                       json={"amount": paise(amount), "speed": "normal", "receipt": idempotency_key[:40],
                             "notes": notes})
        return {"id": r["id"], "status": r.get("status", "pending")}

    def _list(self, path: str, start: datetime, end: datetime) -> list[dict]:
        out, skip = [], 0
        while True:
            r = self._call("GET", path, params={"from": int(start.timestamp()), "to": int(end.timestamp()),
                                                "count": 100, "skip": skip})
            out += r.get("items", [])
            if len(r.get("items", [])) < 100:
                return out
            skip += 100

    def payments_between(self, start: datetime, end: datetime) -> list[dict]:
        return [normalise_payment(p) for p in self._list("/payments", start, end)]

    def refunds_between(self, start: datetime, end: datetime) -> list[dict]:
        return [{"id": r["id"], "payment_id": r["payment_id"], "amount": rupees(r["amount"]),
                 "status": r["status"], "notes": r.get("notes") or {}} for r in self._list("/refunds", start, end)]

    def verify_checkout(self, order_id: str, payment_id: str, signature: str) -> bool:
        expected = sign(f"{order_id}|{payment_id}".encode(), settings.razorpay_key_secret)
        return hmac.compare_digest(expected, signature or "")

    def fetch_payment(self, payment_id: str) -> dict:
        return normalise_payment(self._call("GET", f"/payments/{payment_id}"))

    # ---- polling (outgoing calls only; used when webhooks cannot reach the server) ----
    def link_payments(self, link_id: str) -> list[dict]:
        """Raw payment entities made through a payment link, oldest first."""
        link = self._call("GET", f"/payment_links/{link_id}")
        ids = [p["payment_id"] for p in (link.get("payments") or []) if p.get("payment_id")]
        raws = [self._call("GET", f"/payments/{pid}") for pid in ids]
        return sorted(raws, key=lambda p: p.get("created_at", 0))

    def order_payments(self, order_id: str) -> list[dict]:
        """Raw payment entities made against an order, oldest first."""
        items = self._call("GET", f"/orders/{order_id}/payments").get("items", [])
        return sorted(items, key=lambda p: p.get("created_at", 0))


def normalise_payment(p: dict) -> dict:
    return {"id": p["id"], "order_id": p.get("order_id"), "amount": rupees(p["amount"]),
            "status": p["status"], "method": METHODS.get(p.get("method"), "OTHER"),
            "created_at": datetime.fromtimestamp(p.get("created_at", time.time()), timezone.utc),
            "notes": p.get("notes") or {}, "error": p.get("error_description")}


def verify_webhook(body: bytes, signature: str | None) -> bool:
    """Razorpay signs the raw webhook body with HMAC-SHA256 using the webhook secret."""
    return bool(signature) and hmac.compare_digest(sign(body, settings.razorpay_webhook_secret), signature)


class RazorpaySimulator:
    """Test stand-in for Razorpay. State lives in memory in the API process."""
    name = "razorpay"
    simulated = True

    def __init__(self):
        self.lock = threading.Lock()
        self.orders: dict[str, dict] = {}
        self.links: dict[str, dict] = {}
        self.payments: dict[str, dict] = {}
        self.refunds: dict[str, dict] = {}
        self.deliver: Callable[[bytes, str, str], dict] | None = None   # set by the payments service

    @staticmethod
    def _id(prefix: str) -> str:
        return f"{prefix}_SIM{secrets.token_hex(6).upper()}"

    def create_order(self, amount, receipt, notes, expires_at):
        oid = self._id("order")
        with self.lock:
            self.orders[oid] = {"id": oid, "amount": paise(amount), "receipt": receipt, "notes": notes,
                                "status": "created", "created_at": int(time.time())}
        return {"id": oid}

    def checkout(self, order_id, amount, description, prefill, return_url):
        from urllib.parse import quote
        return {"mode": "redirect", "simulated": True,
                "url": f"{settings.public_api_url}/api/sim-gateway/checkout/{order_id}?return={quote(return_url)}"}

    def create_link(self, amount, expires_at, reference_id, description, customer, notes, callback_url):
        lid = self._id("plink")
        url = f"{settings.public_api_url}/api/sim-gateway/checkout/{lid}"
        with self.lock:
            self.links[lid] = {"id": lid, "amount": paise(amount), "expire_by": int(expires_at.timestamp()),
                               "reference_id": reference_id, "description": description, "customer": customer,
                               "notes": notes, "status": "created", "callback_url": callback_url, "short_url": url}
        return {"id": lid, "short_url": url}

    def cancel_link(self, link_id):
        with self.lock:
            if link_id in self.links and self.links[link_id]["status"] == "created":
                self.links[link_id]["status"] = "cancelled"

    def refund(self, provider_payment_id, amount, idempotency_key, notes):
        rid = self._id("rfnd")
        with self.lock:
            self.refunds[rid] = {"id": rid, "payment_id": provider_payment_id, "amount": paise(amount),
                                 "status": "processed", "notes": {**notes, "receipt": idempotency_key},
                                 "created_at": int(time.time())}
        return {"id": rid, "status": "processed"}

    def payments_between(self, start, end):
        a, b = start.timestamp(), end.timestamp()
        return [normalise_payment(p) for p in self.payments.values() if a <= p["created_at"] < b]

    def refunds_between(self, start, end):
        a, b = start.timestamp(), end.timestamp()
        return [{"id": r["id"], "payment_id": r["payment_id"], "amount": rupees(r["amount"]), "status": r["status"],
                 "notes": r["notes"]} for r in self.refunds.values() if a <= r["created_at"] < b]

    def verify_checkout(self, order_id, payment_id, signature):
        return False   # the simulator confirms by webhook only

    def fetch_payment(self, payment_id):
        return normalise_payment(self.payments[payment_id])

    def link_payments(self, link_id):
        with self.lock:
            return sorted((dict(p) for p in self.payments.values() if p.get("_link_id") == link_id),
                          key=lambda p: p["created_at"])

    def order_payments(self, order_id):
        with self.lock:
            return sorted((dict(p) for p in self.payments.values()
                           if p["order_id"] == order_id and not p.get("_link_id")), key=lambda p: p["created_at"])

    # ---- simulator-only: the "customer pays" on the test checkout page ----
    def target(self, obj_id: str) -> dict | None:
        return self.orders.get(obj_id) or self.links.get(obj_id)

    def pay(self, obj_id: str, method: str = "upi", *, fail: bool = False, deliver_webhook: bool = True,
            amount_override: Decimal | None = None) -> dict:
        with self.lock:
            obj = self.target(obj_id)
            if obj is None:
                raise GatewayError("Unknown order or payment link")
            is_link = obj_id.startswith("plink_")
            if is_link and obj["status"] != "created":
                raise GatewayError(f"This payment link is {obj['status']}")
            if is_link and obj["expire_by"] <= time.time():
                obj["status"] = "expired"
                raise GatewayError("This payment link has expired")
            if not is_link and obj["status"] == "paid":
                raise GatewayError("This order is already paid")
            pid = self._id("pay")
            amount = paise(amount_override) if amount_override is not None else obj["amount"]
            order_id = obj_id if not is_link else self._id("order")
            pay = {"id": pid, "entity": "payment", "amount": amount, "currency": "INR",
                   "status": "failed" if fail else "captured", "order_id": order_id, "method": method,
                   "captured": not fail, "notes": obj["notes"], "created_at": int(time.time()),
                   "error_description": "Payment declined by the bank (simulated)" if fail else None}
            if is_link:
                pay["_link_id"] = obj_id      # simulator bookkeeping for link_payments()
            self.payments[pid] = pay
            if not fail:
                obj["status"] = "paid"
        event = "payment.failed" if fail else ("payment_link.paid" if is_link else "payment.captured")
        payload = {"payment": {"entity": pay}}
        if is_link:
            payload["payment_link"] = {"entity": {"id": obj_id, "status": "paid", "amount": obj["amount"],
                                                  "reference_id": obj["reference_id"], "notes": obj["notes"]}}
        body = json.dumps({"entity": "event", "account_id": "acc_SIMULATOR", "event": event,
                           "contains": list(payload), "payload": payload, "created_at": int(time.time())}).encode()
        result = {"payment_id": pid, "status": pay["status"], "webhook": "not delivered (simulated loss)"}
        if deliver_webhook and self.deliver:
            result["webhook"] = self.deliver(body, sign(body, settings.razorpay_webhook_secret),
                                             f"evt_SIM{secrets.token_hex(6).upper()}")
        return result

    def raise_dispute(self, payment_id: str) -> dict:
        pay = self.payments[payment_id]
        payload = {"payment": {"entity": pay}, "dispute": {"entity": {
            "id": self._id("disp"), "payment_id": payment_id, "amount": pay["amount"], "status": "open"}}}
        body = json.dumps({"entity": "event", "event": "payment.dispute.created", "payload": payload,
                           "contains": ["payment", "dispute"], "created_at": int(time.time())}).encode()
        return self.deliver(body, sign(body, settings.razorpay_webhook_secret), f"evt_SIM{secrets.token_hex(6).upper()}")


_simulator = RazorpaySimulator()


def gateway():
    if settings.payment_gateway == "razorpay":
        return RazorpayGateway()
    return _simulator


def simulator() -> RazorpaySimulator:
    return _simulator
