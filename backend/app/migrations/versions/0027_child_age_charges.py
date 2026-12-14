"""Change request of 14 Dec 2026: child charges by age band (release 1.8.0).

Revision ID: 0027_child_age_charges
"""
from app.migrations.sqlfile import run_sql_file

revision = "0027_child_age_charges"
down_revision = "0026_local_staff_sign_in"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0027_child_age_charges.sql")


def downgrade() -> None:
    pass
