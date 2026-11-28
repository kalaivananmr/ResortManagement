"""Runtime-role grants and permission catalogue (Phase 1).

Revision ID: 0005_runtime_grants
"""
from app.migrations.sqlfile import run_sql_file

revision = "0005_runtime_grants"
down_revision = "0004_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0005_runtime_grants.sql")


def downgrade() -> None:
    pass
