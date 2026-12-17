"""ORM mappings for the Phase 2 booking-engine tables (spec B6.5, B6.6, B6.9, B6.12 and
migration 0006). As in models.py, the schema is owned by the migrations."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, ForeignKey, Text
from sqlalchemy.dialects.postgresql import DATERANGE, ENUM, JSONB, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base

_S = {"schema": "resort_app"}


def _enum(name: str, *values: str) -> ENUM:
    return ENUM(*values, name=name, schema="resort_app", create_type=False)


AllocationStatus = _enum("allocation_status", "HELD", "CONFIRMED", "RELEASED", "EXPIRED")
AllocationKind = _enum("allocation_kind", "BOOKING", "DATE_BLOCK")
BookingStatus = _enum("booking_status", "PENDING_PAYMENT", "CONFIRMED", "CHECKED_IN", "CHECKED_OUT",
                      "CANCELLED", "NO_SHOW", "EXPIRED")
Channel = _enum("enquiry_channel", "VOICE", "WHATSAPP", "WEB", "MOBILE", "WALK_IN")
PaymentState = _enum("booking_payment_state", "NOT_PAID", "ADVANCE_PAID", "FULLY_PAID", "ADDITIONAL_DUE",
                     "OVERDUE", "REFUND_DUE", "PARTIALLY_REFUNDED", "REFUNDED", "NEEDS_REVIEW", "PENDING_BILL")


class Room(Base):
    __tablename__ = "rooms"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    room_code: Mapped[str]
    room_name: Mapped[str]
    max_guests: Mapped[int]
    standard_guest_count: Mapped[int | None]
    sort_order: Mapped[int]
    is_active: Mapped[bool]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    room_type_id: Mapped[int | None] = mapped_column(ForeignKey("resort_app.room_types.id"), default=None)
    size_sqft: Mapped[int | None] = mapped_column(default=None)


class RoomType(Base):
    """CR-1: a kind of room (size, persons per room); rooms of the type copy these when added."""
    __tablename__ = "room_types"
    __table_args__ = {"schema": "resort_app"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    type_name: Mapped[str]
    description: Mapped[str | None]
    size_sqft: Mapped[int | None]
    max_guests: Mapped[int]
    standard_guest_count: Mapped[int | None]
    is_active: Mapped[bool]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    full_name: Mapped[str]
    mobile_e164: Mapped[str]
    email: Mapped[str | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    mobile_verified_at: Mapped[datetime | None]


class InventoryAllocation(Base):
    __tablename__ = "inventory_allocations"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    stay_dates: Mapped[Range] = mapped_column(DATERANGE)
    status: Mapped[str] = mapped_column(AllocationStatus)
    hold_expires_at: Mapped[datetime | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    allocation_kind: Mapped[str] = mapped_column(AllocationKind)
    block_reason: Mapped[str | None]
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("resort_app.users.id"))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("resort_app.customers.id"))
    client_ip: Mapped[str | None]
    device_id: Mapped[str | None]


class AllocationRoom(Base):
    """Rooms covered by an allocation; stay_dates and status are maintained by triggers."""
    __tablename__ = "allocation_rooms"
    __table_args__ = _S
    allocation_id: Mapped[int] = mapped_column(ForeignKey("resort_app.inventory_allocations.id"), primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("resort_app.rooms.id"), primary_key=True)


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    customer_id: Mapped[int] = mapped_column(ForeignKey("resort_app.customers.id"))
    inventory_allocation_id: Mapped[int] = mapped_column(ForeignKey("resort_app.inventory_allocations.id"))
    booking_reference: Mapped[str]
    check_in: Mapped[date]
    check_out: Mapped[date]
    guest_count: Mapped[int]
    adult_count: Mapped[int]
    child_count: Mapped[int]
    status: Mapped[str] = mapped_column(BookingStatus)
    booking_channel: Mapped[str] = mapped_column(Channel)
    currency: Mapped[str]
    confirmed_at: Mapped[datetime | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    idempotency_key: Mapped[str | None]
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("resort_app.users.id"))
    subtotal_amount: Mapped[Decimal | None]
    discount_amount: Mapped[Decimal]
    discount_rule_id: Mapped[int | None] = mapped_column(default=None)
    discount_code: Mapped[str | None] = mapped_column(default=None)
    manual_discount_percent: Mapped[Decimal | None] = mapped_column(default=None)
    manual_discount_reason: Mapped[str | None] = mapped_column(default=None)
    manual_discount_flat: Mapped[Decimal | None] = mapped_column(default=None)   # 18 Dec 2026: flat ₹ discount
    booking_source_id: Mapped[int | None] = mapped_column(default=None)          # 18 Dec 2026: booking source
    discount_by_user_id: Mapped[int | None] = mapped_column(default=None)
    tax_amount: Mapped[Decimal | None]
    total_amount: Mapped[Decimal | None]
    non_refundable_amount: Mapped[Decimal | None]
    payment_state: Mapped[str] = mapped_column(PaymentState)
    amount_paid: Mapped[Decimal]
    amount_due: Mapped[Decimal]
    whole_resort: Mapped[bool]
    package_code: Mapped[str | None] = mapped_column(default=None)   # CR-8: CORPORATE = day outing
    rounding_adjustment: Mapped[Decimal]
    price_list_as_of: Mapped[datetime | None]
    customer_mobile_verified: Mapped[bool]
    cancellation_policy_id: Mapped[int | None]
    cancellation_policy_snapshot: Mapped[dict | None] = mapped_column(JSONB)
    cancelled_at: Mapped[datetime | None]
    cancelled_by: Mapped[str | None]
    cancellation_reason: Mapped[str | None]
    date_change_count: Mapped[int] = mapped_column(default=0)
    enquiry_id: Mapped[int | None]
    checked_in_at: Mapped[datetime | None]
    checked_out_at: Mapped[datetime | None]
    bill_sent_at: Mapped[datetime | None]          # 12 Dec 2026: the bill went to the guest's WhatsApp
    amount_refunded: Mapped[Decimal]
    next_due_at: Mapped[datetime | None]
    payment_state_updated_at: Mapped[datetime | None]


class BookingGuest(Base):
    __tablename__ = "booking_guests"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    guest_name: Mapped[str | None]
    guest_type: Mapped[str]
    age_years: Mapped[int | None]
    id_document_type: Mapped[str | None]
    id_document_number: Mapped[str | None]
    id_verified_by_user_id: Mapped[int | None]
    id_verified_at: Mapped[datetime | None]


class BookingStatusHistory(Base):
    __tablename__ = "booking_status_history"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    old_status: Mapped[str | None] = mapped_column(BookingStatus)
    new_status: Mapped[str] = mapped_column(BookingStatus)
    changed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("resort_app.users.id"))
    change_reason: Mapped[str | None]
    changed_at: Mapped[datetime]


class BookingPriceLine(Base):
    __tablename__ = "booking_price_lines"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    service_date: Mapped[date]
    line_type: Mapped[str]
    description: Mapped[str]
    quantity: Mapped[Decimal]
    unit_amount: Mapped[Decimal]
    tax_amount: Mapped[Decimal]
    line_total: Mapped[Decimal]
    source_rule_id: Mapped[int | None]
    created_at: Mapped[datetime]
    room_id: Mapped[int | None]
    tax_detail: Mapped[list | None] = mapped_column(JSONB)
    amendment_id: Mapped[int | None]
    discount_amount: Mapped[Decimal] = mapped_column(default=Decimal(0))   # D-34: reduction on this line


class BookingTermsAcceptance(Base):
    __tablename__ = "booking_terms_acceptance"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    terms_version_id: Mapped[int] = mapped_column(ForeignKey("resort_app.terms_versions.id"))
    accepted_via: Mapped[str] = mapped_column(Channel)
    accepted_by: Mapped[str]
    staff_user_id: Mapped[int | None]
    rendered_content: Mapped[str] = mapped_column(Text)
    accepted_at: Mapped[datetime]


class PricingRule(Base):
    __tablename__ = "pricing_rules"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    rule_name: Mapped[str]
    rule_type: Mapped[str]
    priority: Mapped[int]
    valid_from: Mapped[date]
    valid_to: Mapped[date | None]
    day_of_week: Mapped[int | None]
    nightly_rate: Mapped[Decimal]
    is_active: Mapped[bool]
    created_at: Mapped[datetime]
    special_date_id: Mapped[int | None]
    min_nights: Mapped[int | None]
    recorded_at: Mapped[datetime]
    superseded_at: Mapped[datetime | None]
    supersedes_id: Mapped[int | None]
    room_id: Mapped[int | None]


class SpecialDate(Base):
    __tablename__ = "special_dates"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    date_type: Mapped[str]
    label: Mapped[str]
    start_date: Mapped[date]
    end_date: Mapped[date]
    is_active: Mapped[bool]
    recorded_at: Mapped[datetime]
    superseded_at: Mapped[datetime | None]
    supersedes_id: Mapped[int | None]


class GuestChargeRule(Base):
    __tablename__ = "guest_charge_rules"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    rule_name: Mapped[str]
    guest_type: Mapped[str]
    included_guest_count: Mapped[int]
    charge_per_guest: Mapped[Decimal]
    valid_from: Mapped[date]
    valid_to: Mapped[date | None]
    is_active: Mapped[bool]
    recorded_at: Mapped[datetime]
    superseded_at: Mapped[datetime | None]
    supersedes_id: Mapped[int | None]


class ChildAgeCharge(Base):
    """14 Dec 2026: what a child of an age band pays per night for an extra bed (0 = free)."""
    __tablename__ = "child_age_charges"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    age_from: Mapped[int]
    age_to: Mapped[int]
    charge_per_night: Mapped[Decimal]
    label: Mapped[str | None]
    is_active: Mapped[bool]
    recorded_at: Mapped[datetime]
    superseded_at: Mapped[datetime | None]
    supersedes_id: Mapped[int | None]


class TaxRule(Base):
    __tablename__ = "tax_rules"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    tax_name: Mapped[str]
    tax_rate: Mapped[Decimal]
    calculation_mode: Mapped[str]
    applies_to: Mapped[str]
    valid_from: Mapped[date]
    valid_to: Mapped[date | None]
    is_active: Mapped[bool]
    taxable_value_min: Mapped[Decimal | None]
    taxable_value_max: Mapped[Decimal | None]
    sac_code: Mapped[str | None]


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    mobile_e164: Mapped[str]
    code_hash: Mapped[str]
    delivery_channel: Mapped[str]
    requested_ip: Mapped[str | None]
    attempts: Mapped[int]
    max_attempts: Mapped[int]
    expires_at: Mapped[datetime]
    verified_at: Mapped[datetime | None]
    created_at: Mapped[datetime]


class BookingAmendment(Base):
    __tablename__ = "booking_amendments"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    amendment_type: Mapped[str]
    old_values: Mapped[dict] = mapped_column(JSONB)
    new_values: Mapped[dict] = mapped_column(JSONB)
    old_allocation_id: Mapped[int | None]
    new_allocation_id: Mapped[int | None]
    price_difference: Mapped[Decimal]
    fee_amount: Mapped[Decimal]
    lower_cost_refunded: Mapped[bool | None]
    old_cancellation_policy_id: Mapped[int | None]
    new_cancellation_policy_id: Mapped[int | None]
    rate_basis: Mapped[str | None]
    requested_via: Mapped[str] = mapped_column(Channel)
    performed_by_user_id: Mapped[int | None]
    created_at: Mapped[datetime]


def current_lines_filter(booking_id: int):
    """Price lines in force: the set written by the latest date change (or the original set)."""
    from sqlalchemy import func, select, or_, and_
    latest = select(func.max(BookingPriceLine.amendment_id)).where(BookingPriceLine.booking_id == booking_id) \
        .scalar_subquery()
    return and_(BookingPriceLine.booking_id == booking_id,
                or_(and_(latest.is_(None), BookingPriceLine.amendment_id.is_(None)),
                    BookingPriceLine.amendment_id == latest))
