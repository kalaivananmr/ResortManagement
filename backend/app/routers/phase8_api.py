"""Phase 8 endpoints: the customer's own area (web and mobile app), privacy requests and retention (A20, D-38),
discounts (D-34) and system health (A19, B11.1)."""
import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_employee, require_permission
from app.db import get_db
from app.services import discounts, health, otp, privacy
from app.services.otp import normalise_mobile

my = APIRouter(prefix="/api/my", tags=["customer: my bookings and data"])
admin = APIRouter(prefix="/api/admin", tags=["admin: privacy, discounts, health"], dependencies=[Depends(require_admin)])
staff = APIRouter(prefix="/api/staff", tags=["staff: discounts"], dependencies=[Depends(require_employee)])


# ---------------------------------------------------------------- the customer's own area

@my.get("/bookings")
def my_bookings(db: Session = Depends(get_db), g: otp.GuestSession = Depends(otp.get_guest)):
    rows = db.execute(text("""
        SELECT b.booking_reference AS reference, b.status::text AS status, b.check_in, (CASE WHEN b.package_code = 'CORPORATE' THEN b.check_in ELSE b.check_out END) AS check_out, b.package_code, b.guest_count,
               b.total_amount, b.amount_due, b.payment_state::text AS payment_state, b.whole_resort, b.discount_amount,
               (CASE WHEN b.whole_resort THEN (SELECT 'Whole ' || lower(rs.property_type) FROM resort_app.resorts rs WHERE rs.id = b.resort_id)
                     ELSE (SELECT string_agg(r.room_name, ' + ' ORDER BY r.sort_order) FROM resort_app.allocation_rooms ar
                     JOIN resort_app.rooms r ON r.id = ar.room_id WHERE ar.allocation_id = b.inventory_allocation_id) END) AS rooms
          FROM resort_app.bookings b WHERE b.customer_id = :c AND b.status::text <> 'EXPIRED'
         ORDER BY b.check_in DESC"""), {"c": g.customer.id}).all()
    return [dict(r._mapping) for r in rows]


@my.get("/profile")
def my_profile(db: Session = Depends(get_db), g: otp.GuestSession = Depends(otp.get_guest)):
    c = g.customer
    return {"full_name": c.full_name, "mobile": c.mobile_e164, "email": c.email, "consents": privacy.consents(db, c.id),
            "requests": [r for r in privacy.export(db, c.id)["requests"]], "response_days": privacy.RESPONSE_DAYS}


class ConsentsIn(BaseModel):
    whatsapp: bool | None = None
    marketing: bool | None = None
    channel: str = Field(default="WEB", pattern="^(WEB|MOBILE)$")


@my.put("/consents")
def my_consents(body: ConsentsIn, db: Session = Depends(get_db), g: otp.GuestSession = Depends(otp.get_guest)):
    return privacy.set_consents(db, g.customer.id, body.whatsapp, body.marketing, body.channel)


@my.get("/data")
def my_data(db: Session = Depends(get_db), g: otp.GuestSession = Depends(otp.get_guest)):
    """A20: see my data - an immediate download, recorded as a completed ACCESS request."""
    privacy.create_request(db, g.customer.id, "ACCESS", "Downloaded from My bookings", "WEB", status="COMPLETED",
                           notes="Data file provided at once")
    data = privacy.export(db, g.customer.id)
    return Response(json.dumps(data, default=str, indent=2), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="my-data.json"'})


@my.post("/requests", status_code=201)
def my_request(body: privacy.RequestIn, db: Session = Depends(get_db), g: otp.GuestSession = Depends(otp.get_guest)):
    return privacy.create_request(db, g.customer.id, body.request_type, body.details, "WEB")


# ---------------------------------------------------------------- privacy requests and retention (A20, D-38)

pm = require_permission("privacy.manage")


class StaffRequestIn(BaseModel):
    mobile: str = Field(min_length=8, max_length=20)
    request_type: str = Field(pattern="^(ACCESS|CORRECTION|DELETION|WITHDRAW_CONSENT)$")
    details: str | None = Field(default=None, max_length=1000)
    channel: str = Field(default="VOICE", pattern="^(VOICE|WHATSAPP|WALK_IN|WEB)$")


@admin.get("/privacy/requests")
def privacy_requests(status: str | None = Query(default=None, pattern="^(OPEN|COMPLETED|REJECTED)$"),
                     db: Session = Depends(get_db), _: CurrentUser = Depends(pm)):
    return privacy.list_requests(db, get_resort(db), status)


@admin.post("/privacy/requests", status_code=201)
def privacy_request_for_customer(body: StaffRequestIn, db: Session = Depends(get_db), user: CurrentUser = Depends(pm)):
    """A request received by phone, WhatsApp or at the desk."""
    cid = db.execute(text("SELECT id FROM resort_app.customers WHERE resort_id = :r AND mobile_e164 = :m"),
                     {"r": get_resort(db).id, "m": normalise_mobile(body.mobile)}).scalar()
    if cid is None:
        raise HTTPException(404, "No customer with this mobile number")
    return privacy.create_request(db, cid, body.request_type, body.details, body.channel, recorded_by=user.user_id)


@admin.get("/privacy/requests/{rid}/data")
def privacy_request_data(rid: int, db: Session = Depends(get_db), _: CurrentUser = Depends(pm)):
    return privacy.export(db, privacy.get_request(db, rid)["customer_id"])


@admin.post("/privacy/requests/{rid}/decide")
def privacy_decide(rid: int, body: privacy.DecisionIn, db: Session = Depends(get_db), user: CurrentUser = Depends(pm)):
    return privacy.decide(db, get_resort(db), rid, body, user.user_id)


@admin.get("/privacy/retention")
def retention(db: Session = Depends(get_db), _: CurrentUser = Depends(pm)):
    return privacy.retention_status(db, get_resort(db))


@admin.post("/privacy/retention/run")
def retention_run(db: Session = Depends(get_db), user: CurrentUser = Depends(pm)):
    return privacy.run_retention(db, get_resort(db), actor=user.user_id)


# ---------------------------------------------------------------- discounts (D-34)

dm = require_permission("discount.manage")


@admin.get("/discounts")
def list_discounts(db: Session = Depends(get_db), _: CurrentUser = Depends(dm)):
    return discounts.list_rules(db, get_resort(db))


@admin.post("/discounts", status_code=201)
def add_discount(body: discounts.DiscountIn, db: Session = Depends(get_db), user: CurrentUser = Depends(dm)):
    return discounts.save_rule(db, get_resort(db), body, user.user_id)


@admin.put("/discounts/{rid}")
def edit_discount(rid: int, body: discounts.DiscountIn, db: Session = Depends(get_db), user: CurrentUser = Depends(dm)):
    return discounts.save_rule(db, get_resort(db), body, user.user_id, rid)


@admin.post("/discounts/generate", status_code=201)
def generate_discount(body: discounts.GenerateIn, db: Session = Depends(get_db), user: CurrentUser = Depends(dm)):
    """CR-4: a code made from the guest's mobile number, valid only for that number and until the expiry date."""
    return discounts.generate(db, get_resort(db), body, user.user_id)


@staff.get("/discount-settings")
def discount_settings(db: Session = Depends(get_db), user: CurrentUser = Depends(require_employee)):
    from app.services.config_service import effective_config
    cfg = effective_config(db, get_resort(db).id)
    return {"manual_max_percent": cfg.manual_discount_max_percent, "can_give": "discount.manual" in user.permissions}


# ---------------------------------------------------------------- system health (B11.1)

@admin.get("/health")
def system_health(db: Session = Depends(get_db), _: CurrentUser = Depends(require_permission("system.health"))):
    return health.checks(db)
