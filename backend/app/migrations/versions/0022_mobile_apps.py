"""Change request of 10 Dec 2026: owner and front desk Android apps (app keys, expenses.enter permission).

Revision ID: 0022_mobile_apps
"""
from app.migrations.sqlfile import run_sql_file

revision = "0022_mobile_apps"
down_revision = "0021_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0022_mobile_apps.sql")


def downgrade() -> None:
    pass
