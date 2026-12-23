"""Change request of 18 Dec 2026: booking sources, flat manual discount, deposit at booking (release 1.11.0).

Revision ID: 0029_booking_sources_deposits
"""
from app.migrations.sqlfile import run_sql_file

revision = "0029_booking_sources_deposits"
down_revision = "0028_corporate_enquiries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0029_booking_sources_deposits.sql")


def downgrade() -> None:
    pass
