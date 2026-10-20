from __future__ import annotations

import asyncio
import re
from logging.config import fileConfig

from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from vestry.config import settings
from vestry.ledger.db import _normalize_ledger_dsn

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

if "target_metadata" in config.attributes:
    target_metadata = config.attributes["target_metadata"]
else:
    # CLI revision/autogenerate and programmatic callers retain full metadata.
    import vestry.imports.models  # noqa: F401
    from vestry.ledger.models import Base

    target_metadata = Base.metadata


config.set_main_option("sqlalchemy.url", _normalize_ledger_dsn(settings.ledger_db_dsn))


def _include_object(object_, _name, type_, _reflected, _compare_to) -> bool:
    """Keep canonical read views out of table autogeneration."""
    if type_ == "table" and bool(getattr(object_, "info", {}).get("is_view")):
        return False
    return True


def _ledger_schema() -> str | None:
    schema = settings.ledger_db_schema
    if not schema:
        return None
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        raise ValueError("LEDGER_DB_SCHEMA must be a simple PostgreSQL identifier")
    return schema


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=_include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    schema = _ledger_schema()
    if schema:
        connection.execute(text(f'SET search_path TO "{schema}", public'))
        connection.commit()
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        version_table_schema=schema,
        include_object=_include_object,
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
