"""Customer booking endpoints (B8.11: /auth/otp, /availability, /quotes, /holds, /bookings/{ref}).

D-16 (decided): guests have no login account. They verify their mobile number by OTP and
receive a short-lived guest session token (header X-Guest-Token). Availability and quotes
need no sign-in. Staff and the chatbot use the same availability and pricing engine (A16-18).
"""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_resort
from app.db import get_db
from app.models_booking import Booking
from app.services import holds, inventory, otp, terms_service
from app.services.food import FoodIn
from app.services.pricing import StayRequest, active_rooms, build_quote

router = APIRouter(prefix="/api", tags=["booking (customer)"])


def client_ip(request: Request) -> str | None:
    """The caller's address for the per-IP limits. X-Forwarded-For is trusted only behind our own proxy."""
    from app.config import settings
    fwd = request.headers.get("X-Forwarded-For") if settings.trust_forwarded_for else None
    return fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else None)


class StayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_in: date
    check_out: date
    room_ids: list[int] = Field(default_factory=list, max_length=20)
    whole_resort: bool = False
    adults: int = Field(ge=0, le=100)
    child_ages: list[int] = Field(default_factory=list, max_length=50)
    food: list[FoodIn] = Field(default_factory=list, max_length=200)    # meal choices (A8.3)
    promo_code: str | None = Field(default=None, max_length=40)        # D-34
    mobile: str | None = Field(default=None, max_length=20)            # CR-4: checks a code issued for one number
    package: Literal["CORPORATE"] | None = None                       # CR-8: corporate day outing (check_out ignored)

    def to_request(self) -> StayRequest:
        for a in self.child_ages:
            if a < 0 or a > 17:
                raise HTTPException(422, "Child ages must be between 0 and 17")
        return StayRequest(check_in=self.check_in, check_out=self.check_out, adults=self.adults,
                           child_ages=self.child_ages, room_ids=self.room_ids, whole_resort=self.whole_resort,
                           food=self.food, promo_code=self.promo_code, package=self.package,
                           customer_mobile=otp.normalise_mobile(self.mobile) if self.mobile and self.mobile.strip() else None)


class OtpRequestIn(BaseModel):
    mobile: str = Field(min_length=8, max_length=20)


class OtpVerifyIn(BaseModel):
    mobile: str = Field(min_length=8, max_length=20)
    code: str = Field(min_length=4, max_length=8)


@router.post("/auth/otp/request")
def otp_request(body: OtpRequestIn, request: Request, db: Session = Depends(get_db)):
    return otp.request_otp(db, get_resort(db), body.mobile, client_ip(request))


@router.post("/auth/otp/verify")
def otp_verify(body: OtpVerifyIn, db: Session = Depends(get_db)):
    return otp.verify_otp(db, get_resort(db), body.mobile, body.code)


@router.get("/rooms")
def rooms(db: Session = Depends(get_db)):
    from app.models_booking import RoomType
    resort = get_resort(db)
    types = {t.id: t.type_name for t in db.scalars(select(RoomType).where(RoomType.resort_id == resort.id))}
    return [{"id": r.id, "code": r.room_code, "name": r.room_name, "max_guests": r.max_guests,
             "standard_guest_count": r.standard_guest_count, "room_type": types.get(r.room_type_id),
             "size_sqft": r.size_sqft} for r in active_rooms(db, resort.id)]


@router.get("/availability")
def availability(start: date, days: int = Query(14, ge=1, le=62), db: Session = Depends(get_db)):
    return inventory.calendar(db, get_resort(db), start, days, detail=False)


@router.post("/quotes")
def quote(body: StayIn, db: Session = Depends(get_db)):
    """A9.2: itemised price; valid only until `valid_until`. Availability is informational."""
    resort = get_resort(db)
    q = build_quote(db, resort, body.to_request())
    taken = inventory.conflicts(db, resort.id, [r["id"] for r in q["rooms"]], q["check_in"], q["check_out"])
    q["available"] = not taken
    q["unavailable_room_ids"] = sorted({t["room_id"] for t in taken})
    q.pop("guest_list", None)
    return q


@router.get("/booking-documents")
def booking_documents(db: Session = Depends(get_db)):
    """The terms, house rules and privacy notice a guest accepts with a booking (A5.11)."""
    resort = get_resort(db)
    out = {}
    for dt in terms_service.DOCUMENT_TYPES:
        v = terms_service.current_version(db, resort.id, dt)
        r = terms_service.render_for(db, resort, v.content)
        out[dt] = {"version": v.version_label, "publishable": r["publishable"],
                   "rendered": r["rendered"] if r["publishable"] else None, "missing": r["missing"]}
    return out


class HoldIn(StayIn):
    full_name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    accept_terms: bool = False
    channel: str = Field(default="WEB", pattern="^(WEB|MOBILE)$")
    whatsapp_opt_in: bool = False      # A12.3: "Send me booking updates on WhatsApp" (not pre-ticked)
    marketing_opt_in: bool = False     # A20: marketing consent, separate from the booking (not pre-ticked)


@router.post("/holds", status_code=201)
def create_hold(body: HoldIn, request: Request, db: Session = Depends(get_db),
                guest: otp.GuestSession = Depends(otp.get_guest),
                idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                device_id: str | None = Header(default=None, alias="X-Device-Id")):
    resort = get_resort(db)
    cust = guest.customer
    cust.full_name = body.full_name.strip()
    if body.email:
        cust.email = body.email.strip()
    ctx = holds.HoldContext(channel=body.channel, accepted_by="CUSTOMER", actor_user_id=None,
                            mobile_verified=cust.mobile_verified_at is not None, ip=client_ip(request),
                            device_id=device_id, idempotency_key=idempotency_key)
    b = holds.create_hold(db, resort, body.to_request(), cust, ctx, body.accept_terms)
    if body.whatsapp_opt_in:
        from app.services import messaging
        messaging.record_consent(db, cust.id, True, body.channel)
    if body.marketing_opt_in:
        from app.services import privacy
        privacy.set_consents(db, cust.id, None, True, body.channel)
    return holds.booking_view(db, b, staff=False)


@router.get("/bookings/{reference}")
def my_booking(reference: str, db: Session = Depends(get_db), guest: otp.GuestSession = Depends(otp.get_guest)):
    """DB-015: a customer can only see their own booking."""
    b = db.scalar(select(Booking).where(Booking.booking_reference == reference))
    if b is None or b.customer_id != guest.customer.id:
        raise HTTPException(404, "Booking not found")
    return holds.booking_view(db, b, staff=False)
