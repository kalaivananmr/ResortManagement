"""Phase 5: operations (check-in/out, ID copies, deposits, enquiries, reports).

Revision ID: 0010_operations
"""
from app.migrations.sqlfile import run_sql_file

revision = "0010_operations"
down_revision = "0009_cancellation_date_change"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0010_operations.sql")


def downgrade() -> None:
    pass
