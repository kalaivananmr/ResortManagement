"""Phase 8: discounts, walk-in, privacy and retention, reports, hardening.

Revision ID: 0013_hardening
"""
from app.migrations.sqlfile import run_sql_file

revision = "0013_hardening"
down_revision = "0012_whatsapp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0013_hardening.sql")


def downgrade() -> None:
    pass
