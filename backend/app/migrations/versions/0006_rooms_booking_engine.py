"""Phase 2: rooms, per-room inventory, pricing extensions, OTP verification.

Revision ID: 0006_rooms_booking_engine
"""
from app.migrations.sqlfile import run_sql_file

revision = "0006_rooms_booking_engine"
down_revision = "0005_runtime_grants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0006_rooms_booking_engine.sql")


def downgrade() -> None:
    pass
