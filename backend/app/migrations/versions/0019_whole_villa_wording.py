"""Change request of 9 Dec 2026: no rooms shown anywhere; the property is called the whole villa.

Revision ID: 0019_whole_villa_wording
"""
from app.migrations.sqlfile import run_sql_file

revision = "0019_whole_villa_wording"
down_revision = "0018_whole_villa_only"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0019_whole_villa_wording.sql")


def downgrade() -> None:
    pass
