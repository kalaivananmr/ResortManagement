"""Phase 7: WhatsApp chatbot, handover, opt-in, notification templates.

Revision ID: 0012_whatsapp
"""
from app.migrations.sqlfile import run_sql_file

revision = "0012_whatsapp"
down_revision = "0011_food"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0012_whatsapp.sql")


def downgrade() -> None:
    pass
