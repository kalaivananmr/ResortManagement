"""Branding: administrator-chosen application colour.

Revision ID: 0014_branding
"""
from app.migrations.sqlfile import run_sql_file

revision = "0014_branding"
down_revision = "0013_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0014_branding.sql")


def downgrade() -> None:
    pass
