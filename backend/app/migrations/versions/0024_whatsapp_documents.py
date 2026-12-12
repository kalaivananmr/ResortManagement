"""Change request of 12 Dec 2026: WhatsApp booking form, rules PDF with the confirmation, bill PDF at check-out.

Revision ID: 0024_whatsapp_documents
"""
from app.migrations.sqlfile import run_sql_file

revision = "0024_whatsapp_documents"
down_revision = "0023_account_categories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql_file("0024_whatsapp_documents.sql")


def downgrade() -> None:
    pass
