"""Change request of 9 Dec 2026: whole villa only (the room-wise split is removed).

Revision ID: 0018_whole_villa_only
"""
from app.migrations.sqlfile import run_sql_file

revision = "0018_whole_villa_only"
down_revision = "0017_corporate_package"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0018_whole_villa_only.sql")


def downgrade() -> None:
    pass
