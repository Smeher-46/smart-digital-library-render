"""Alembic environment.

The database URL comes from the application settings
(``app.core.config.settings.database_url``, i.e. the ``DATABASE_URL``
environment variable / ``.env`` file) so credentials are never hard-coded
here or in ``alembic.ini``.

Overrides, in priority order (useful for tests and one-off runs):
1. ``config.attributes["database_url"]`` when Alembic is driven
   programmatically (see ``tests/test_auth_phase2.py``).
2. ``alembic -x db_url=<url> ...`` on the command line.
3. ``settings.database_url``.
"""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import app.models  # noqa: F401  (registers every table on Base.metadata)
from app.core.config import settings
from app.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    url = config.attributes.get("database_url")
    if not url:
        x_args = context.get_x_argument(as_dictionary=True)
        url = x_args.get("db_url")
    return url or settings.database_url


def run_migrations_offline() -> None:
    """Run migrations without a live database connection (SQL script mode)."""
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live database connection."""
    # A caller (e.g. a test) may supply an existing connection.
    connectable = config.attributes.get("connection")
    if connectable is not None:
        context.configure(
            connection=connectable,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_database_url()
    connect_args = (
        {"check_same_thread": False}
        if configuration["sqlalchemy.url"].startswith("sqlite")
        else {}
    )
    engine = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
