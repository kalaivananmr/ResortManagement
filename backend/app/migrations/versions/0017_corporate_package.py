"""Change requests of 8 Dec 2026: corporate package (day outing, whole villa, price per person).

Revision ID: 0017_corporate_package
"""
from app.migrations.sqlfile import run_sql_file

revision = "0017_corporate_package"
down_revision = "0016_whole_villa_advance_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0017_corporate_package.sql")


def downgrade() -> None:
    pass
