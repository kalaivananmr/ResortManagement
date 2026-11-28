"""Enum values (B6.12.1) in their own step, committed before any use.

Revision ID: 0002_enum_values
"""
from alembic import op

from app.migrations.sqlfile import run_sql_file

revision = "0002_enum_values"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        run_sql_file("0002_enum_values.sql")


def downgrade() -> None:
    pass  # PostgreSQL cannot drop enum values
