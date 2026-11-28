"""Required indexes (B7).

Revision ID: 0004_indexes
"""
from app.migrations.sqlfile import run_sql_file

revision = "0004_indexes"
down_revision = "0003_extensions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0004_indexes.sql")


def downgrade() -> None:
    pass
