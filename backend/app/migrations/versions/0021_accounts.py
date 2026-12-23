"""Change request of 10 Dec 2026: simple accounts (expenses, monthly profit or loss, financial-year summary).

Revision ID: 0021_accounts
"""
from app.migrations.sqlfile import run_sql_file

revision = "0021_accounts"
down_revision = "0020_gst_switch"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0021_accounts.sql")


def downgrade() -> None:
    pass
