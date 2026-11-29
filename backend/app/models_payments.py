"""ORM mappings for the Phase 3 payment tables (spec B6.10, B6.12.5a, B6.12.8, migration 0008)."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, ForeignKey
from sqlalchemy.dialects.postgresql import ENUM, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base

_S = {"schema": "resort_app"}
PaymentStatus = ENUM("INITIATED", "PENDING", "SUCCESS", "FAILED", "PARTIALLY_REFUNDED", "REFUNDED",
                     "NEEDS_REVIEW", "DISPUTED", name="payment_status", schema="resort_app", create_type=False)
PaymentKind = ENUM("ADVANCE", "BALANCE", "FULL", "ADDITIONAL", name="payment_kind", schema="resort_app",
                   create_type=False)
PaymentMethod = ENUM("UPI", "CARD", "NET_BANKING", "WALLET", "BANK_TRANSFER", "CASH", "OTHER",
                     name="payment_method", schema="resort_app", create_type=False)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    payment_kind: Mapped[str] = mapped_column(PaymentKind)
    provider: Mapped[str]
    provider_order_id: Mapped[str | None]
    provider_payment_id: Mapped[str | None]
    idempotency_key: Mapped[str]
    amount: Mapped[Decimal]
    currency: Mapped[str]
    status: Mapped[str] = mapped_column(PaymentStatus)
    verified_at: Mapped[datetime | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    method: Mapped[str | None] = mapped_column(PaymentMethod)
    is_offline: Mapped[bool]
    offline_reference: Mapped[str | None]
    recorded_by_user_id: Mapped[int | None]
    verified_by_user_id: Mapped[int | None]
    failure_reason: Mapped[str | None]
    provider_order_expires_at: Mapped[datetime | None]
    gateway_payload: Mapped[dict | None] = mapped_column(JSONB)


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("resort_app.payments.id"))
    provider_refund_id: Mapped[str | None]
    idempotency_key: Mapped[str]
    amount: Mapped[Decimal]
    status: Mapped[str]
    reason: Mapped[str | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    method: Mapped[str | None] = mapped_column(PaymentMethod)
    initiated_by_user_id: Mapped[int | None]
    approved_by_user_id: Mapped[int | None]
    refund_type: Mapped[str]


class PaymentLink(Base):
    __tablename__ = "payment_links"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    payment_id: Mapped[int | None]
    purpose: Mapped[str]
    provider: Mapped[str]
    provider_link_id: Mapped[str | None]
    short_url: Mapped[str | None]
    amount: Mapped[Decimal]
    status: Mapped[str]
    sent_via_whatsapp: Mapped[bool]
    sent_via_email: Mapped[bool]
    created_by_user_id: Mapped[int]
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime]


class ScheduleRow(Base):
    __tablename__ = "booking_payment_schedule"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    payment_component: Mapped[str]
    due_at: Mapped[datetime]
    amount_due: Mapped[Decimal]
    amount_paid: Mapped[Decimal]
    status: Mapped[str]


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    document_type: Mapped[str]
    document_number: Mapped[str]
    original_invoice_id: Mapped[int | None]
    taxable_amount: Mapped[Decimal]
    tax_amount: Mapped[Decimal]
    total_amount: Mapped[Decimal]
    tax_breakdown: Mapped[dict] = mapped_column(JSONB)
    issued_at: Mapped[datetime]
    refund_id: Mapped[int | None]
    printed_count: Mapped[int]


class ReconItem(Base):
    __tablename__ = "payment_reconciliation_items"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    settlement_date: Mapped[date]
    payment_id: Mapped[int | None]
    refund_id: Mapped[int | None]
    provider_reference: Mapped[str | None]
    mismatch_type: Mapped[str]
    status: Mapped[str]
    resolved_by_user_id: Mapped[int | None]
    resolution_notes: Mapped[str | None]
    created_at: Mapped[datetime]
