"""Payment endpoints: guest payments and receipts, the Razorpay webhook, the Razorpay checkout
verification, and the Razorpay SIMULATOR checkout page (test environments only)."""
import html
from decimal import Decimal

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_resort
from app.config import settings
from app.services import stay as stay_dates
from app.db import SessionLocal, get_db
from app.models_booking import Booking
from app.models_payments import Payment
from app.services import gateway as gw
from app.services import holds, otp, payments
from app.services.terms_service import fmt_inr

router = APIRouter(prefix="/api", tags=["payments"])


def _own_booking(db: Session, ref: str, guest: otp.GuestSession) -> Booking:
    b = db.scalar(select(Booking).where(Booking.booking_reference == ref))
    if b is None or b.customer_id != guest.customer.id:
        raise HTTPException(404, "Booking not found")
    return b


class PayIn(BaseModel):
    option: str = Field(pattern="^(ADVANCE|FULL|BALANCE)$")
    return_url: str | None = None


@router.post("/bookings/{ref}/payments")
def start_payment(ref: str, body: PayIn, db: Session = Depends(get_db), guest: otp.GuestSession = Depends(otp.get_guest)):
    """Start an online payment. The booking is confirmed only when the gateway confirms the payment."""
    resort = get_resort(db)
    b = _own_booking(db, ref, guest)
    return payments.start_online_payment(db, resort, b, body.option,
                                         body.return_url or f"{settings.public_web_url}/book?ref={ref}")


@router.get("/bookings/{ref}/payment")
def my_payment(ref: str, db: Session = Depends(get_db), guest: otp.GuestSession = Depends(otp.get_guest)):
    b = _own_booking(db, ref, guest)
    v = payments.payment_view(db, b)
    for p in v["payments"]:
        p.pop("recorded_by_user_id"), p.pop("verified_by_user_id")
    return {**holds.booking_view(db, b, staff=False), "payment_detail": v}


@router.get("/bookings/{ref}/receipts/{payment_id}")
def my_receipt(ref: str, payment_id: int, db: Session = Depends(get_db),
               guest: otp.GuestSession = Depends(otp.get_guest)):
    b = _own_booking(db, ref, guest)
    p = db.get(Payment, payment_id)
    if p is None or p.booking_id != b.id:
        raise HTTPException(404, "Receipt not found")
    return payments.receipt(db, get_resort(db), p)


@router.get("/booking-status/{ref}")
def booking_status(ref: str, db: Session = Depends(get_db)):
    """Minimal status for the page a guest returns to after paying by link (no personal data)."""
    b = db.scalar(select(Booking).where(Booking.booking_reference == ref))
    if b is None:
        raise HTTPException(404, "Booking not found")
    return {"reference": b.booking_reference, "status": b.status, "payment_state": b.payment_state,
            "check_in": b.check_in, "check_out": stay_dates.last_day(b), "package": b.package_code}


class RazorpayVerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.post("/payments/razorpay/verify")
def razorpay_verify(body: RazorpayVerifyIn, db: Session = Depends(get_db),
                    guest: otp.GuestSession = Depends(otp.get_guest)):
    """Razorpay Checkout handler: verify the signature, then fetch the payment from Razorpay (A5.4:
    the browser's word is never enough)."""
    g = gw.gateway()
    if not g.verify_checkout(body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature):
        raise HTTPException(400, "Payment signature is not valid")
    p = g.fetch_payment(body.razorpay_payment_id)
    raw = {"id": p["id"], "order_id": p["order_id"], "amount": gw.paise(p["amount"]), "status": p["status"],
           "method": {v: k for k, v in gw.METHODS.items()}.get(p["method"], "other"), "notes": p["notes"]}
    return {"outcome": payments.apply_gateway_payment(db, get_resort(db), raw, "PAYMENT")}


@router.post("/webhooks/payments/razorpay", include_in_schema=True)
async def razorpay_webhook(request: Request, x_razorpay_signature: str | None = Header(default=None),
                           x_razorpay_event_id: str | None = Header(default=None)):
    body = await request.body()
    return _process_webhook(body, x_razorpay_signature, x_razorpay_event_id)


def _process_webhook(body: bytes, signature: str | None, event_id: str | None) -> dict:
    if not gw.verify_webhook(body, signature):
        from app.services.health import record_security_event
        record_security_event("WEBHOOK_SIGNATURE_REJECTED", "razorpay", {"event_id": event_id, "bytes": len(body)})
    with SessionLocal() as db:
        try:
            out = payments.handle_webhook(db, get_resort(db), body, signature, event_id)
            db.commit()
            return out
        except Exception:
            db.rollback()
            raise


gw.simulator().deliver = _process_webhook   # the simulator posts its webhooks through the same code


# ---------------------------------------------------------------- Razorpay simulator (test only)

sim = APIRouter(prefix="/api/sim-gateway", tags=["razorpay simulator (test only)"])


def _sim_enabled():
    if settings.payment_gateway != "simulator" or not settings.simulators_allowed:
        raise HTTPException(404, "Not found")


PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Razorpay simulator</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#0b1c3d;margin:0;display:grid;place-items:center;min-height:100vh}}
.card{{background:#fff;border-radius:12px;width:420px;padding:26px 30px;box-shadow:0 20px 50px rgba(0,0,0,.35)}}
.tag{{background:#fdf3dc;color:#8a5a00;border:1px solid #ecd39a;border-radius:6px;padding:8px 10px;font-size:13px}}
h1{{font-size:18px;margin:14px 0 2px}} .amt{{font-size:30px;font-weight:700;margin:8px 0 16px;color:#0b1c3d}}
button{{width:100%;padding:12px;margin:6px 0;border:0;border-radius:8px;font-size:15px;font-weight:600;cursor:pointer}}
.pay{{background:#3395ff;color:#fff}} .fail{{background:#fff;color:#b42318;border:1px solid #b42318}}
label{{font-size:13px;color:#444;display:block;margin:10px 0}} small{{color:#666}}</style></head><body>
<div class="card"><div class="tag" data-testid="sim-banner"><b>Razorpay SIMULATOR</b> — test environment. No money moves.
Razorpay keys are not configured yet.</div>
<h1>{title}</h1><small>{ref}</small><div class="amt" data-testid="sim-amount">{amount}</div>{error}
<form method="post" action="/api/sim-gateway/pay/{obj_id}"><input type="hidden" name="return_url" value="{ret}">
<label>Method <select name="method" data-testid="sim-method"><option value="upi">UPI</option><option value="card">Card</option>
<option value="netbanking">Net banking</option></select></label>
<label><input type="checkbox" name="lose_webhook" value="1" data-testid="sim-lose-webhook"> Simulate a lost webhook (for reconciliation tests)</label>
<button class="pay" name="outcome" value="pay" data-testid="sim-pay">Pay {amount}</button>
<button class="fail" name="outcome" value="fail" data-testid="sim-fail">Simulate a failed payment</button></form></div></body></html>"""


@sim.get("/checkout/{obj_id}", response_class=HTMLResponse, dependencies=[Depends(_sim_enabled)])
def sim_checkout(obj_id: str, request: Request, error: str | None = None):
    s = gw.simulator()
    obj = s.target(obj_id)
    if obj is None:
        raise HTTPException(404, "Unknown order or payment link")
    ret = request.query_params.get("return") or obj.get("callback_url") or settings.public_web_url
    notes = obj.get("notes") or {}
    from app.auth import get_resort as _resort
    from app.db import SessionLocal as _S
    with _S() as db:
        name = _resort(db).name
    return PAGE.format(title=html.escape(name), ref=html.escape(f"Booking {notes.get('booking_ref', '')}"),
                       amount=html.escape(fmt_inr(gw.rupees(obj["amount"]))), obj_id=html.escape(obj_id),
                       ret=html.escape(ret),
                       error=f'<p style="color:#b42318" data-testid="sim-error">{html.escape(error)}</p>' if error else "")


@sim.post("/pay/{obj_id}", dependencies=[Depends(_sim_enabled)])
def sim_pay(obj_id: str, outcome: str = Form("pay"), method: str = Form("upi"), lose_webhook: str | None = Form(None),
            return_url: str = Form(settings.public_web_url)):
    from urllib.parse import quote
    try:
        res = gw.simulator().pay(obj_id, method, fail=outcome == "fail", deliver_webhook=not lose_webhook)
    except gw.GatewayError as e:
        return RedirectResponse(f"/api/sim-gateway/checkout/{obj_id}?error={quote(str(e))}", status_code=303)
    sep = "&" if "?" in return_url else "?"
    return RedirectResponse(f"{return_url}{sep}sim_status={res['status']}", status_code=303)


class SimPayIn(BaseModel):
    method: str = "upi"
    fail: bool = False
    deliver_webhook: bool = True
    amount: Decimal | None = None


@sim.post("/api-pay/{obj_id}", dependencies=[Depends(_sim_enabled)])
def sim_api_pay(obj_id: str, body: SimPayIn):
    """Test automation: pay an order or link without the browser page."""
    try:
        return gw.simulator().pay(obj_id, body.method, fail=body.fail, deliver_webhook=body.deliver_webhook,
                                  amount_override=body.amount)
    except gw.GatewayError as e:
        raise HTTPException(409, str(e))


@sim.post("/dispute/{payment_id}", dependencies=[Depends(_sim_enabled)])
def sim_dispute(payment_id: str):
    return gw.simulator().raise_dispute(payment_id)
