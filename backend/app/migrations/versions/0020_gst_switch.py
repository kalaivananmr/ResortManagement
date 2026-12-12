"""Change request of 9 Dec 2026: GST can be switched off by the administrator.

Revision ID: 0020_gst_switch
"""
from app.migrations.sqlfile import run_sql_file

revision = "0020_gst_switch"
down_revision = "0019_whole_villa_wording"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0020_gst_switch.sql")


def downgrade() -> None:
    pass
