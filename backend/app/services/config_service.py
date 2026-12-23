"""Resort configuration (A2, A4, A5.8, A6.3, A6.5, A5.6, A5.12).

Configuration is effective-dated (B6.3). Every change is audited with the
previous and new values (A13). Values for open decisions stay NULL so the
related feature stays off until the administrator sets them (B13, C1).
"""
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Resort, ResortConfiguration
from app.services.audit import changed_only, write_audit

EDITABLE_FIELDS = [
    "check_in_time", "check_out_time",
    "max_total_guests", "max_adults", "max_children", "min_total_guests", "standard_guest_count",
    "child_max_age",
    "advance_amount", "hold_duration_minutes", "food_selection_cutoff_hours",
    "min_nights", "max_nights", "max_advance_booking_days", "same_day_booking_cutoff",
    "max_active_holds_per_customer", "payment_link_validity_minutes",
    "balance_deadline_type", "balance_deadline_value", "rounding_rule",
    "date_change_cutoff_hours", "max_date_changes", "date_change_fee_type", "date_change_fee_value",
    "refund_lower_date_change_cost", "date_change_horizon_value", "date_change_horizon_unit",
    "date_change_rate_basis",
    "visitor_hours_start", "visitor_hours_end", "quiet_hours_start", "quiet_hours_end",
    "pool_hours_start", "pool_hours_end", "pool_child_supervision_age", "smoking_cleaning_fee",
    "outside_alcohol_policy", "pet_policy",
    # Phase 2 (decisions of 28 Nov 2026, docs/decisions.md)
    "children_count_in_standard", "free_child_max_age", "quote_validity_minutes",
    "otp_validity_minutes", "otp_max_attempts", "otp_requests_per_mobile_per_hour",
    "otp_requests_per_ip_per_hour", "holds_per_customer_per_day", "holds_per_ip_per_hour",
    # Phase 3 (decisions D-26)
    "offline_balance_methods",
    # Phase 4 (D-18)
    "resort_cancel_refund_percent",
    # Phase 5 (D-20, D-21, D-22, D-23; GST on service charges configurable)
    "service_charges_taxable", "gst_enabled", "early_checkin_charge", "late_checkout_charge", "security_deposit_amount",
    "id_copy_retention_days", "late_arrival_alert_hours",
    # Phase 6 (item 7)
    "food_late_change_allowed",
    # Phase 7 (D-35)
    "staff_hours_start", "staff_hours_end", "chatbot_enabled", "chatbot_unanswered_limit",
    # Phase 8 (D-38 retention, D-34 manual discounts)
    "personal_data_retention_years", "personal_data_retention_months", "manual_discount_max_percent",
    # Change requests of 4 Dec 2026 (CR-6 room split by configuration, CR-7 advance flat or percent)
    "rooms_bookable_separately", "advance_type",
    # CR-8 (8 Dec 2026): corporate package
    "corporate_enabled", "corporate_rate_per_person", "corporate_min_persons", "corporate_max_persons",
    "corporate_check_in_time", "corporate_check_out_time", "corporate_alcohol_policy",
]


class ConfigValues(BaseModel):
    """Validated configuration values. Rules mirror the database CHECK constraints
    so the administrator gets a clear message; the database remains the backstop."""

    model_config = ConfigDict(extra="forbid")

    check_in_time: time
    check_out_time: time
    max_total_guests: int = Field(gt=0)
    max_adults: int | None = Field(default=None, ge=0)
    max_children: int | None = Field(default=None, ge=0)
    min_total_guests: int | None = Field(default=None, gt=0)
    standard_guest_count: int | None = Field(default=None, gt=0)
    child_max_age: int = Field(ge=0, le=17)
    advance_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    hold_duration_minutes: int = Field(gt=0)
    food_selection_cutoff_hours: int = Field(ge=0)
    min_nights: int | None = Field(default=None, ge=1)
    max_nights: int | None = Field(default=None, ge=1)
    max_advance_booking_days: int | None = Field(default=None, gt=0)
    same_day_booking_cutoff: time | None = None
    max_active_holds_per_customer: int = Field(ge=1)
    payment_link_validity_minutes: int | None = Field(default=None, ge=15, le=1440)
    balance_deadline_type: Literal["IMMEDIATE", "HOURS_BEFORE_CHECKIN", "DAYS_BEFORE_CHECKIN", "AT_CHECK_OUT",
                                   "CUSTOM"] | None = None
    balance_deadline_value: int | None = Field(default=None, ge=0)
    rounding_rule: Literal["NONE", "NEAREST_1", "NEAREST_10"] | None = None
    date_change_cutoff_hours: int | None = Field(default=None, ge=0)
    max_date_changes: int | None = Field(default=None, ge=0)
    date_change_fee_type: Literal["NONE", "FIXED", "PERCENT"] = "NONE"
    date_change_fee_value: Decimal = Field(default=Decimal("0"), ge=0)
    refund_lower_date_change_cost: bool = False
    date_change_horizon_value: int | None = Field(default=None, gt=0)
    date_change_horizon_unit: Literal["WEEKS", "MONTHS"] | None = None
    date_change_rate_basis: Literal["ORIGINAL_RATE_CARD", "ORIGINAL_AVERAGE"] = "ORIGINAL_RATE_CARD"
    visitor_hours_start: time | None = None
    visitor_hours_end: time | None = None
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    pool_hours_start: time | None = None
    pool_hours_end: time | None = None
    pool_child_supervision_age: int | None = Field(default=None, ge=0, le=17)
    smoking_cleaning_fee: Decimal | None = Field(default=None, ge=0)
    outside_alcohol_policy: Literal["PRIVATE_ROOMS_ONLY", "NOT_PERMITTED"] | None = None
    pet_policy: Literal["NOT_PERMITTED", "PET_FRIENDLY_ROOMS"] | None = None
    children_count_in_standard: bool = True
    free_child_max_age: int | None = Field(default=None, ge=0, le=17)
    quote_validity_minutes: int = Field(default=30, gt=0)
    otp_validity_minutes: int = Field(default=5, ge=1, le=30)
    otp_max_attempts: int = Field(default=5, ge=1, le=10)
    otp_requests_per_mobile_per_hour: int = Field(default=5, gt=0)
    otp_requests_per_ip_per_hour: int = Field(default=20, gt=0)
    holds_per_customer_per_day: int | None = Field(default=None, gt=0)
    holds_per_ip_per_hour: int | None = Field(default=None, gt=0)
    offline_balance_methods: Literal["UPI", "CASH", "UPI_CASH"] | None = None
    resort_cancel_refund_percent: Decimal = Field(default=Decimal("100"), ge=0, le=100)
    service_charges_taxable: bool = False
    gst_enabled: bool = True
    early_checkin_charge: Decimal | None = Field(default=None, ge=0)
    late_checkout_charge: Decimal | None = Field(default=None, ge=0)
    security_deposit_amount: Decimal | None = Field(default=None, gt=0)
    id_copy_retention_days: int | None = Field(default=None, gt=0, le=3650)
    late_arrival_alert_hours: int = Field(default=2, ge=0, le=48)
    food_late_change_allowed: bool = True
    staff_hours_start: time = time(10, 0)
    staff_hours_end: time = time(18, 0)
    chatbot_enabled: bool = True
    chatbot_unanswered_limit: int = Field(default=2, ge=1, le=5)
    personal_data_retention_years: int | None = Field(default=None, ge=0, le=20)
    personal_data_retention_months: int | None = Field(default=None, ge=0, le=11)
    manual_discount_max_percent: Decimal | None = Field(default=None, gt=0, le=100)
    rooms_bookable_separately: bool = False
    advance_type: Literal["FLAT", "PERCENT"] = "FLAT"
    corporate_enabled: bool = False
    corporate_rate_per_person: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    corporate_min_persons: int | None = Field(default=None, gt=0, le=1000)
    corporate_max_persons: int | None = Field(default=None, gt=0, le=1000)
    corporate_check_in_time: time | None = None
    corporate_check_out_time: time | None = None
    corporate_alcohol_policy: Literal["OUTSIDE_ALLOWED", "NOT_PERMITTED"] | None = None

    @model_validator(mode="after")
    def _cross_field(self):
        if self.corporate_enabled and None in (self.corporate_rate_per_person, self.corporate_min_persons,
                                               self.corporate_max_persons, self.corporate_check_in_time,
                                               self.corporate_check_out_time, self.corporate_alcohol_policy):
            raise ValueError("To offer the corporate package, set its rate per person, minimum and maximum persons, "
                             "check-in and check-out times and alcohol rule")
        if (self.corporate_min_persons and self.corporate_max_persons
                and self.corporate_max_persons < self.corporate_min_persons):
            raise ValueError("Corporate package: maximum persons cannot be below the minimum")
        if (self.corporate_check_in_time and self.corporate_check_out_time
                and self.corporate_check_out_time <= self.corporate_check_in_time):
            raise ValueError("Corporate package: check-out time must be after check-in time (same day)")
        if self.advance_type == "PERCENT" and not (0 < self.advance_amount <= 100):
            raise ValueError("A percentage advance must be more than 0 and at most 100")
        if self.min_nights and self.max_nights and self.max_nights < self.min_nights:
            raise ValueError("Maximum nights must be greater than or equal to minimum nights")
        if self.min_total_guests and self.min_total_guests > self.max_total_guests:
            raise ValueError("Minimum guests cannot exceed maximum total guests")
        for part in ("max_adults", "max_children"):
            v = getattr(self, part)
            if v is not None and v > self.max_total_guests:
                raise ValueError(f"{part.replace('_', ' ').capitalize()} cannot exceed maximum total guests")
        if self.standard_guest_count and self.standard_guest_count > self.max_total_guests:
            raise ValueError("Whole-resort standard occupancy cannot exceed maximum total guests")
        y, m = self.personal_data_retention_years, self.personal_data_retention_months
        if (y is None) != (m is None):
            raise ValueError("Set both the years and the months of the personal-data retention period (0 months is allowed)")
        if y is not None and y * 12 + m == 0:
            raise ValueError("The personal-data retention period must be at least 1 month")
        if self.staff_hours_end <= self.staff_hours_start:
            raise ValueError("Staff hours must end after they start")
        if self.free_child_max_age is not None and self.free_child_max_age > self.child_max_age:
            raise ValueError("Free-child age cannot be above the child maximum age")
        if (self.date_change_horizon_value is None) != (self.date_change_horizon_unit is None):
            raise ValueError("Date-change horizon needs both a value and a unit (weeks or months)")
        if self.date_change_fee_type == "NONE" and self.date_change_fee_value != 0:
            raise ValueError("Change fee value must be 0 when fee type is NONE")
        if self.date_change_fee_type == "PERCENT" and self.date_change_fee_value > 100:
            raise ValueError("Percentage change fee cannot exceed 100")
        if (self.balance_deadline_type in ("HOURS_BEFORE_CHECKIN", "DAYS_BEFORE_CHECKIN")
                and self.balance_deadline_value is None):
            raise ValueError("Balance deadline needs a number of hours or days")
        return self


CONSTRAINT_MESSAGES = {
    "excl_config_overlap": "The effective period overlaps an existing configuration period",
    "resort_configuration_resort_id_effective_from_key": "A configuration already starts on that date",
    "resort_configuration_payment_link_validity_minutes_check": "Payment link validity must be between 15 and 1440 minutes",
}


def snapshot(cfg: ResortConfiguration) -> dict:
    data = {f: getattr(cfg, f) for f in EDITABLE_FIELDS}
    data.update(id=cfg.id, effective_from=cfg.effective_from, effective_to=cfg.effective_to)
    return data


def _raise_integrity(exc: IntegrityError) -> None:
    name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    msg = CONSTRAINT_MESSAGES.get(name, f"Rejected by database rule {name}")
    code = status.HTTP_409_CONFLICT if name in ("excl_config_overlap",
                                                "resort_configuration_resort_id_effective_from_key") \
        else status.HTTP_422_UNPROCESSABLE_ENTITY
    raise HTTPException(code, {"message": msg, "constraint": name}) from exc


def list_versions(db: Session, resort_id: int) -> list[ResortConfiguration]:
    return list(db.scalars(select(ResortConfiguration)
                           .where(ResortConfiguration.resort_id == resort_id)
                           .order_by(ResortConfiguration.effective_from)))


def resort_today(db: Session, resort_id: int) -> date:
    """Today's date in the resort's time zone (A19: business times use the resort time zone)."""
    from zoneinfo import ZoneInfo
    resort = db.get(Resort, resort_id)
    return datetime.now(ZoneInfo(resort.timezone)).date()


def effective_config(db: Session, resort_id: int, on: date | None = None) -> ResortConfiguration:
    on = on or resort_today(db, resort_id)
    cfg = db.scalar(select(ResortConfiguration).where(
        ResortConfiguration.resort_id == resort_id,
        ResortConfiguration.effective_from <= on,
        or_(ResortConfiguration.effective_to.is_(None), ResortConfiguration.effective_to >= on),
    ))
    if cfg is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"No resort configuration is effective on {on}; bookings cannot be accepted")
    return cfg


WHOLE_VILLA_ONLY = "Rooms are not booked separately any more: guests and staff book the whole villa only"


def _refuse_room_split(values: ConfigValues, already_on: bool) -> None:
    """9 Dec 2026: the room-wise split was removed. Nobody can switch it on; a value that is already on
    (an installation not yet migrated) may be saved unchanged."""
    if values.rooms_bookable_separately and not already_on:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, WHOLE_VILLA_ONLY)


def update_config(db: Session, resort: Resort, config_id: int, values: ConfigValues, actor_id: int) -> ResortConfiguration:
    cfg = db.get(ResortConfiguration, config_id)
    if cfg is None or cfg.resort_id != resort.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Configuration not found")
    _refuse_room_split(values, cfg.rooms_bookable_separately)
    before = snapshot(cfg)
    for k, v in values.model_dump().items():
        setattr(cfg, k, v)
    cfg.updated_at = datetime.now(timezone.utc)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        _raise_integrity(exc)
    b, a = changed_only(before, snapshot(cfg))
    if a:
        write_audit(db, resort_id=resort.id, actor_user_id=actor_id, entity_name="resort_configuration",
                    entity_id=cfg.id, action="UPDATE", before=b, after=a)
    return cfg


def set_gst(db: Session, resort: Resort, enabled: bool, actor_id: int) -> dict:
    """14 Dec 2026: add or remove GST in one step (Villa & pricing > Taxes). Changes the configuration in force
    today; bookings already made keep the GST they were priced with."""
    cfg = effective_config(db, resort.id)
    if cfg.gst_enabled != enabled:
        cfg.gst_enabled = enabled
        cfg.updated_at = datetime.now(timezone.utc)
        db.flush()
        write_audit(db, resort_id=resort.id, actor_user_id=actor_id, entity_name="resort_configuration",
                    entity_id=cfg.id, action="UPDATE", before={"gst_enabled": not enabled},
                    after={"gst_enabled": enabled})
    return {"gst_enabled": cfg.gst_enabled, "configuration_id": cfg.id}


def create_version(db: Session, resort: Resort, values: ConfigValues, effective_from: date,
                   effective_to: date | None, close_previous: bool, actor_id: int) -> ResortConfiguration:
    if effective_to and effective_to < effective_from:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Effective-to date is before effective-from date")
    try:
        on_now = effective_config(db, resort.id).rooms_bookable_separately
    except HTTPException:   # no configuration in force yet
        on_now = False
    _refuse_room_split(values, on_now)
    now = datetime.now(timezone.utc)
    if close_previous:
        prev = db.scalar(select(ResortConfiguration).where(
            ResortConfiguration.resort_id == resort.id,
            ResortConfiguration.effective_from < effective_from,
            or_(ResortConfiguration.effective_to.is_(None),
                ResortConfiguration.effective_to >= effective_from)))
        if prev is not None:
            old_to = prev.effective_to
            prev.effective_to = effective_from - timedelta(days=1)
            prev.updated_at = now
            write_audit(db, resort_id=resort.id, actor_user_id=actor_id, entity_name="resort_configuration",
                        entity_id=prev.id, action="CLOSE_PERIOD",
                        before={"effective_to": old_to}, after={"effective_to": prev.effective_to})
    cfg = ResortConfiguration(resort_id=resort.id, effective_from=effective_from, effective_to=effective_to,
                              currency="INR", created_at=now, updated_at=now, **values.model_dump())
    db.add(cfg)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        _raise_integrity(exc)
    write_audit(db, resort_id=resort.id, actor_user_id=actor_id, entity_name="resort_configuration",
                entity_id=cfg.id, action="CREATE_VERSION", before=None, after=snapshot(cfg))
    return cfg
