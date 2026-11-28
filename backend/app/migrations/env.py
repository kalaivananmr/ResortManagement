"""Alembic environment.

Migrations run as the migration role (MIGRATION_DATABASE_URL), never as the
runtime role (spec B6.1, B10).
"""
from alembic import context
from sqlalchemy import create_engine, pool

from app.config import settings


def run_migrations_online() -> None:
    engine = create_engine(settings.migration_database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            version_table_schema="public",
            transaction_per_migration=True,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
