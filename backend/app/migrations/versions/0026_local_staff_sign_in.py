"""Change request of 12 Dec 2026 (third): staff sign in with a password kept by the booking service.

Revision ID: 0026_local_staff_sign_in
"""
from app.migrations.sqlfile import run_sql_file

revision = "0026_local_staff_sign_in"
down_revision = "0025_upi_payment_check"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0026_local_staff_sign_in.sql")


def downgrade() -> None:
    pass
