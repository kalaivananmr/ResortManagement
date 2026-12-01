"""Version 1.1: room types, whole-property type and capacity, user access configuration, UPI IDs,
mobile-bound expiring discount codes.

Revision ID: 0015_property_access_discounts
"""
from app.migrations.sqlfile import run_sql_file

revision = "0015_property_access_discounts"
down_revision = "0014_branding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0015_property_access_discounts.sql")


def downgrade() -> None:
    pass
