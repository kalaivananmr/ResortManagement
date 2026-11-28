"""Schema migration 002: extensions (B6.12.1 - B6.12.12).

B6.12.11 (discount_rules) is excluded: it is conditional on open decision D-34.

Revision ID: 0003_extensions
"""
from app.migrations.sqlfile import run_sql_file

revision = "0003_extensions"
down_revision = "0002_enum_values"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0003_extensions.sql")


def downgrade() -> None:
    raise NotImplementedError("Not reversible; restore from backup")
