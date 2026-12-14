"""ORM mappings for the Phase 1 tables. The schema itself is owned by the
Alembic migrations (spec B6); these classes only map existing columns."""
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import BigInteger, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Resort(Base):
    __tablename__ = "resorts"
    __table_args__ = {"schema": "resort_app"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str]
    code: Mapped[str]
    timezone: Mapped[str]
    is_active: Mapped[bool]
    legal_name: Mapped[str | None]
    gstin: Mapped[str | None]
    billing_address: Mapped[str | None]
    state_name: Mapped[str | None]
    invoice_prefix: Mapped[str]
    brand_color: Mapped[str]
    property_type: Mapped[str] = mapped_column(default="Resort")         # CR-1: "Villa", "Resort", ...
    whole_property_capacity: Mapped[int | None] = mapped_column(default=None)
    upi_ids: Mapped[list] = mapped_column(JSONB, default=list)            # CR-3: up to 9 UPI IDs
    payment_check_mobile: Mapped[str | None] = mapped_column(default=None)   # 12 Dec 2026: "payment received?"
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class ResortConfiguration(Base):
    __tablename__ = "resort_configuration"
    __table_args__ = {"schema": "resort_app"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    effective_from: Mapped[date]
    effective_to: Mapped[date | None]
    check_in_time: Mapped[time]
    check_out_time: Mapped[time]
    max_total_guests: Mapped[int]
    max_adults: Mapped[int | None]
    max_children: Mapped[int | None]
    advance_amount: Mapped[Decimal]
    advance_type: Mapped[str] = mapped_column(default="FLAT")                    # CR-7: FLAT (₹) or PERCENT of total
    rooms_bookable_separately: Mapped[bool] = mapped_column(default=False)     # CR-6: off = whole property only
    hold_duration_minutes: Mapped[int]
    food_selection_cutoff_hours: Mapped[int]
    currency: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    min_total_guests: Mapped[int | None]
    standard_guest_count: Mapped[int | None]
    min_nights: Mapped[int | None]
    max_nights: Mapped[int | None]
    max_advance_booking_days: Mapped[int | None]
    same_day_booking_cutoff: Mapped[time | None]
    max_active_holds_per_customer: Mapped[int]
    payment_link_validity_minutes: Mapped[int | None]
    date_change_cutoff_hours: Mapped[int | None]
    max_date_changes: Mapped[int | None]
    date_change_fee_type: Mapped[str]
    date_change_fee_value: Mapped[Decimal]
    refund_lower_date_change_cost: Mapped[bool]
    date_change_horizon_value: Mapped[int | None]
    date_change_horizon_unit: Mapped[str | None]
    date_change_rate_basis: Mapped[str]
    balance_deadline_type: Mapped[str | None]
    balance_deadline_value: Mapped[int | None]
    rounding_rule: Mapped[str | None]
    child_max_age: Mapped[int]
    visitor_hours_start: Mapped[time | None]
    visitor_hours_end: Mapped[time | None]
    quiet_hours_start: Mapped[time | None]
    quiet_hours_end: Mapped[time | None]
    pool_hours_start: Mapped[time | None]
    pool_hours_end: Mapped[time | None]
    pool_child_supervision_age: Mapped[int | None]
    smoking_cleaning_fee: Mapped[Decimal | None]
    outside_alcohol_policy: Mapped[str | None]
    pet_policy: Mapped[str | None]
    children_count_in_standard: Mapped[bool]
    free_child_max_age: Mapped[int | None]
    quote_validity_minutes: Mapped[int]
    otp_validity_minutes: Mapped[int]
    otp_max_attempts: Mapped[int]
    otp_requests_per_mobile_per_hour: Mapped[int]
    otp_requests_per_ip_per_hour: Mapped[int]
    holds_per_customer_per_day: Mapped[int | None]
    holds_per_ip_per_hour: Mapped[int | None]
    offline_balance_methods: Mapped[str | None]
    resort_cancel_refund_percent: Mapped[Decimal]
    service_charges_taxable: Mapped[bool]
    gst_enabled: Mapped[bool] = mapped_column(default=True)   # 9 Dec 2026: off = no GST on new quotes
    early_checkin_charge: Mapped[Decimal | None]
    late_checkout_charge: Mapped[Decimal | None]
    security_deposit_amount: Mapped[Decimal | None]
    id_copy_retention_days: Mapped[int | None]
    late_arrival_alert_hours: Mapped[int]
    food_late_change_allowed: Mapped[bool]
    staff_hours_start: Mapped[time]
    staff_hours_end: Mapped[time]
    chatbot_enabled: Mapped[bool]
    chatbot_unanswered_limit: Mapped[int]
    personal_data_retention_years: Mapped[int | None]
    personal_data_retention_months: Mapped[int | None]
    manual_discount_max_percent: Mapped[Decimal | None]
    # CR-8 (8 Dec 2026): corporate package (day outing, whole villa, price per person with food)
    corporate_enabled: Mapped[bool] = mapped_column(default=False)
    corporate_rate_per_person: Mapped[Decimal | None]
    corporate_min_persons: Mapped[int | None]
    corporate_max_persons: Mapped[int | None]
    corporate_check_in_time: Mapped[time | None]
    corporate_check_out_time: Mapped[time | None]
    corporate_alcohol_policy: Mapped[str | None]


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"schema": "resort_app"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    identity_provider_subject: Mapped[str]
    display_name: Mapped[str]
    email: Mapped[str | None]
    is_active: Mapped[bool]
    created_at: Mapped[datetime]
    # 12 Dec 2026: staff other than administrators sign in with these (no Keycloak account). See local_auth.
    username: Mapped[str | None] = mapped_column(default=None)
    password_hash: Mapped[str | None] = mapped_column(default=None)


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = {"schema": "resort_app"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    role_code: Mapped[str]
    role_name: Mapped[str]


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = {"schema": "resort_app"}
    user_id: Mapped[int] = mapped_column(ForeignKey("resort_app.users.id"), primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("resort_app.roles.id"), primary_key=True)


class Permission(Base):
    __tablename__ = "permissions"
    __table_args__ = {"schema": "resort_app"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    permission_code: Mapped[str]
    description: Mapped[str]


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = {"schema": "resort_app"}
    role_id: Mapped[int] = mapped_column(ForeignKey("resort_app.roles.id"), primary_key=True)
    permission_id: Mapped[int] = mapped_column(ForeignKey("resort_app.permissions.id"), primary_key=True)


class UserMenuAccess(Base):
    """CR-2: the administrator's change to one user's menu (granted = added, not granted = removed)."""
    __tablename__ = "user_menu_access"
    __table_args__ = {"schema": "resort_app"}
    user_id: Mapped[int] = mapped_column(ForeignKey("resort_app.users.id"), primary_key=True)
    menu_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    granted: Mapped[bool]
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("resort_app.users.id"))
    updated_at: Mapped[datetime]


class TermsVersion(Base):
    __tablename__ = "terms_versions"
    __table_args__ = {"schema": "resort_app"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    document_type: Mapped[str] = mapped_column(String(30))
    version_label: Mapped[str] = mapped_column(String(30))
    content: Mapped[str] = mapped_column(Text)
    effective_from: Mapped[datetime]
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("resort_app.users.id"))
    created_at: Mapped[datetime]


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = {"schema": "resort_app"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("resort_app.users.id"))
    entity_name: Mapped[str]
    entity_id: Mapped[str]
    action: Mapped[str]
    before_data: Mapped[dict | None] = mapped_column(JSONB)
    after_data: Mapped[dict | None] = mapped_column(JSONB)
    correlation_id: Mapped[str | None]
    created_at: Mapped[datetime]
