"""Change requests of 4 Dec 2026: room split by configuration (whole villa otherwise); advance as flat or percent.

Revision ID: 0016_whole_villa_advance_type
"""
from app.migrations.sqlfile import run_sql_file

revision = "0016_whole_villa_advance_type"
down_revision = "0015_property_access_discounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0016_whole_villa_advance_type.sql")


def downgrade() -> None:
    pass
