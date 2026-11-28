"""Baseline schema: spec B6.2 - B6.11.

Revision ID: 0001_baseline
"""
from app.migrations.sqlfile import run_sql_file

revision = "0001_baseline"
down_revision = "0000_runtime_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0001_baseline.sql")


def downgrade() -> None:
    raise NotImplementedError("Baseline is not reversible; drop the database instead")
