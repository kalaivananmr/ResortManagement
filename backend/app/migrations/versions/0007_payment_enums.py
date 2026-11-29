"""Phase 3 enum value PENDING_BILL in its own step.

Revision ID: 0007_payment_enums
"""
from alembic import op

from app.migrations.sqlfile import run_sql_file

revision = "0007_payment_enums"
down_revision = "0006_rooms_booking_engine"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        run_sql_file("0007_payment_enums.sql")


def downgrade() -> None:
    pass  # PostgreSQL cannot drop enum values
