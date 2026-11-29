"""Phase 3: payments, refunds, invoices, webhooks, reconciliation.

Revision ID: 0008_payments
"""
from app.migrations.sqlfile import run_sql_file

revision = "0008_payments"
down_revision = "0007_payment_enums"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0008_payments.sql")


def downgrade() -> None:
    pass
