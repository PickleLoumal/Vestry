from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from vestry.config import settings
from vestry.ledger.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _normalize_ledger_dsn(raw_dsn: str) -> str:
    """Rewrite a libpq-style DSN for the asyncpg SQLAlchemy dialect.

    * Swaps the scheme to ``postgresql+asyncpg://``.
    * Converts the ``sslmode`` query parameter (libpq) to ``ssl``
      (asyncpg).  ``sslmode=disable`` removes the param entirely;
      any other value becomes ``ssl=require``.
    """
    from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

    dsn = raw_dsn.strip()
    if dsn.startswith("postgresql://"):
        dsn = dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
    elif dsn.startswith("postgres://"):
        dsn = dsn.replace("postgres://", "postgresql+asyncpg://", 1)

    parsed = urlparse(dsn)
    params = parse_qs(parsed.query)

    if "sslmode" in params:
        sslmode = params.pop("sslmode")[0].lower()
        if sslmode != "disable":
            params["ssl"] = ["require"]
        new_query = urlencode(params, doseq=True)
        dsn = urlunparse(parsed._replace(query=new_query))

    return dsn


config.set_main_option("sqlalchemy.url", _normalize_ledger_dsn(settings.ledger_db_dsn))


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
