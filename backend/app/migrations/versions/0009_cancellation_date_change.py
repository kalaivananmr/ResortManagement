"""Phase 4: cancellation, refunds by policy, resort cancellation, date change.

Revision ID: 0009_cancellation_date_change
"""
from app.migrations.sqlfile import run_sql_file

revision = "0009_cancellation_date_change"
down_revision = "0008_payments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0009_cancellation_date_change.sql")


def downgrade() -> None:
    pass
