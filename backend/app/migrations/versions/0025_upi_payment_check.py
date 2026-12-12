"""Change request of 12 Dec 2026 (second): UPI QR payment screenshots and the payment check on the resort's WhatsApp.

Revision ID: 0025_upi_payment_check
"""
from app.migrations.sqlfile import run_sql_file

revision = "0025_upi_payment_check"
down_revision = "0024_whatsapp_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0025_upi_payment_check.sql")


def downgrade() -> None:
    pass
