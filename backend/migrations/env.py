"""Alembic environment (ADR-0014).

The DDL itself lives in backend/sql/*.sql. Alembic provides ordering, execution and
version bookkeeping — the things that matter once the schema is composed from many
modules (DATABASE_DESIGN.md §9).
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

url = os.environ.get("ERP_DATABASE_ADMIN_URL") or config.get_main_option("sqlalchemy.url")


def run_migrations_offline() -> None:
    context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=pool.NullPool, future=True)
    with engine.connect() as connection:
        # `transaction_per_migration` (epic E44, ADR-0053): one transaction per migration, not one transaction for the
        # whole upgrade. Alembic's default holds every pending migration in a single transaction, so on a large
        # installation the upgrade is one long transaction that takes every lock it needs for its whole length and
        # rolls back everything if the last migration fails. One transaction per migration means a failure leaves the
        # migrations before it applied — the version table says where the installation got to, and the next run
        # continues from there. The canonical SQL is idempotent (`IF NOT EXISTS`, `DROP ... IF EXISTS`, `ON CONFLICT`),
        # so a migration that is re-run after a failure converges rather than colliding.
        context.configure(
            connection=connection,
            target_metadata=None,
            transaction_per_migration=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
