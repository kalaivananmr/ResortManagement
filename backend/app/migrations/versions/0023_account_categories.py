"""Change request of 11 Dec 2026: account categories (expense and income heads) set by the administrator, and
other income entries.

Revision ID: 0023_account_categories
"""
from app.migrations.sqlfile import run_sql_file

revision = "0023_account_categories"
down_revision = "0022_mobile_apps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0023_account_categories.sql")


def downgrade() -> None:
    pass
