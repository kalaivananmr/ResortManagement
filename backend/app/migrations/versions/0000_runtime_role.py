"""Create the application runtime role (B10: runtime role must not own tables).

Revision ID: 0000_runtime_role
"""
import os

from alembic import op

revision = "0000_runtime_role"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    pw = os.environ.get("RUNTIME_DB_PASSWORD", "runtime_dev_pw").replace("'", "''")
    op.execute(
        "DO $$ BEGIN "
        "IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'resort_app_runtime') THEN "
        "CREATE ROLE resort_app_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS; "
        "END IF; END $$;"
    )
    op.execute(f"ALTER ROLE resort_app_runtime WITH LOGIN PASSWORD '{pw}'")


def downgrade() -> None:
    op.execute("DROP ROLE IF EXISTS resort_app_runtime")
