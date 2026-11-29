"""Phase 6: food (menus, prices, selections, deadline, kitchen sheet).

Revision ID: 0011_food
"""
from app.migrations.sqlfile import run_sql_file

revision = "0011_food"
down_revision = "0010_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0011_food.sql")


def downgrade() -> None:
    pass
