"""Change request of 14 Dec 2026: corporate enquiries (release 1.9.0).

Revision ID: 0028_corporate_enquiries
"""
from app.migrations.sqlfile import run_sql_file

revision = "0028_corporate_enquiries"
down_revision = "0027_child_age_charges"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0028_corporate_enquiries.sql")


def downgrade() -> None:
    pass
