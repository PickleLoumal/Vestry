"""
Async PostgreSQL database management for self-hosted ledger.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from vestry.config import settings
from vestry.ledger.fx_publication import advance_publication, take_pending_ledgers
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.logging import get_logger

logger = get_logger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_engine_lock = asyncio.Lock()

LedgerDatabaseRole = Literal["credit_runtime", "credit_admin"]
_DATABASE_ROLE_NAMES: dict[LedgerDatabaseRole, str] = {
    "credit_runtime": "vestry_credit_runtime",
    "credit_admin": "vestry_credit_admin",
}
_database_role: ContextVar[LedgerDatabaseRole | None] = ContextVar(
    "vestry_ledger_database_role",
    default=None,
)
_unit_of_work_session: ContextVar[AsyncSession | None] = ContextVar(
    "vestry_ledger_unit_of_work_session",
    default=None,
)


def current_ledger_unit_of_work() -> AsyncSession | None:
    """The coordinating owner's transaction, without opening another scope."""
    return _unit_of_work_session.get()


@contextmanager
def ledger_database_role_scope(role: LedgerDatabaseRole) -> Iterator[None]:
    """Constrain a session to a dedicated non-BYPASSRLS database role."""

    token = _database_role.set(role)
    try:
        yield
    finally:
        _database_role.reset(token)


@contextmanager
def ledger_unit_of_work_scope(session: AsyncSession | None) -> Iterator[None]:
    """Make one caller-owned Ledger transaction authoritative in this context.

    Repositories may keep their narrow ``session_scope`` interface while a
    coordinating service owns the commit/rollback boundary. A borrowed session
    is never committed, rolled back, closed, or reconfigured by a nested
    repository. Nesting is allowed only for the exact same session so two units
    of work cannot be mixed accidentally.
    """

    if session is None:
        yield
        return

    current = _unit_of_work_session.get()
    if current is not None:
        if current is not session:
            raise RuntimeError("cannot mix Ledger unit-of-work sessions")
        yield
        return

    token = _unit_of_work_session.set(session)
    try:
        yield
    finally:
        _unit_of_work_session.reset(token)


def _quote_schema_identifier(schema: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        raise ValueError("LEDGER_DB_SCHEMA must be a simple PostgreSQL identifier")
    return f'"{schema}"'


def _normalize_ledger_dsn(raw_dsn: str) -> str:
    """Ensure DSN uses SQLAlchemy asyncpg dialect."""
    dsn = raw_dsn.strip()
    dsn = _normalize_asyncpg_query_params(dsn)
    if dsn.startswith("postgresql://"):
        return dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
    if dsn.startswith("postgres://"):
        return dsn.replace("postgres://", "postgresql+asyncpg://", 1)
    return dsn


def _normalize_asyncpg_query_params(dsn: str) -> str:
    parsed = urlsplit(dsn)
    if not parsed.query:
        return dsn

    params = parse_qsl(parsed.query, keep_blank_values=True)
    normalized: list[tuple[str, str]] = []
    has_ssl = any(key == "ssl" for key, _value in params)
    for key, value in params:
        if key != "sslmode":
            normalized.append((key, value))
            continue
        if has_ssl:
            continue
        # asyncpg accepts libpq SSL modes through its ``ssl`` argument.
        normalized.append(("ssl", value.lower()))
        has_ssl = True

    return urlunsplit(parsed._replace(query=urlencode(normalized)))


@asynccontextmanager
async def ledger_notification_connection():
    """Dedicated session to the ledger database, which can differ from runtime."""
    import asyncpg

    dsn = settings.ledger_db_notification_dsn or settings.ledger_db_dsn
    dsn = _normalize_asyncpg_query_params(dsn).replace(
        "postgresql+asyncpg://", "postgresql://", 1
    )
    connection = await asyncpg.connect(dsn, statement_cache_size=0)
    try:
        yield connection
    finally:
        await connection.close()


async def initialize_ledger_engine() -> AsyncEngine:
    """Create the async engine/session factory once and reuse globally."""
    global _engine, _session_factory

    if _engine is not None and _session_factory is not None:
        return _engine

    async with _engine_lock:
        if _engine is not None and _session_factory is not None:
            return _engine

        dsn = _normalize_ledger_dsn(settings.ledger_db_dsn)
        connect_args: dict[str, int] = {}
        statement_cache_size = settings.ledger_db_statement_cache_size
        if statement_cache_size is not None:
            # Supabase's transaction-mode pooler rotates physical PG connections per
            # transaction, so cloud mode disables asyncpg's prepared-statement cache.
            # Local mode leaves asyncpg's default cache enabled.
            connect_args["statement_cache_size"] = statement_cache_size
        _engine = create_async_engine(
            dsn,
            pool_pre_ping=settings.ledger_db_pool_pre_ping,
            pool_size=settings.ledger_db_pool_size,
            max_overflow=settings.ledger_db_max_overflow,
            pool_timeout=settings.ledger_db_pool_timeout,
            connect_args=connect_args,
        )
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

        logger.info(
            "ledger_engine_initialized",
            mode=settings.ledger_db_mode,
            pool_pre_ping=settings.ledger_db_pool_pre_ping,
            pool_size=settings.ledger_db_pool_size,
            max_overflow=settings.ledger_db_max_overflow,
            statement_cache_size=statement_cache_size,
        )
        return _engine


def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return initialized async session factory."""
    if _session_factory is None:
        msg = "Ledger engine is not initialized. Call initialize_ledger_engine() first."
        raise RuntimeError(msg)
    return _session_factory


async def _apply_session_context(session: AsyncSession) -> None:
    schema = settings.ledger_db_schema
    if schema:
        await session.execute(
            text(f"SET search_path TO {_quote_schema_identifier(schema)}, public")
        )

    database_role = _database_role.get()
    if database_role is not None:
        role_name = _DATABASE_ROLE_NAMES[database_role]
        await session.execute(text(f'SET LOCAL ROLE "{role_name}"'))

    owner_user_id = get_ledger_owner_user_id()
    if owner_user_id:
        await session.execute(
            text("SELECT set_config('app.current_user_id', :user_id, true)"),
            {"user_id": owner_user_id},
        )


@asynccontextmanager
async def session_scope(
    *, independent: bool = False
) -> AsyncGenerator[AsyncSession, None]:
    """
    Provide an async session with automatic transaction handling.

    When a coordinating service has installed a Ledger unit of work, yield its
    session without taking transaction ownership. The outer coordinator alone
    commits or rolls back.

    An independent transaction owns external cache persistence even while a
    caller holds a read snapshot. It never commits the caller's session.
    """
    unit_of_work_session = _unit_of_work_session.get()
    if unit_of_work_session is not None and not independent:
        yield unit_of_work_session
        return

    async with independent_session_scope() as session:
        yield session


async def _commit_and_publish_fx(session):
    await session.commit()
    ledgers = take_pending_ledgers(session)
    if ledgers:
        # A subsequent reader also advances an outstanding frontier if the
        # process exits between the settlement commit and publication.
        try:
            await _apply_session_context(session)
            for ledger_id in ledgers:
                await advance_publication(session, ledger_id)
            await session.commit()
        except SQLAlchemyError:
            # The business write is already committed. A historical read will
            # retry publication against the committed observation frontier.
            await session.rollback()
            logger.warning("fx_publication_deferred", exc_info=True)


@asynccontextmanager
async def independent_session_scope(
    *,
    connection: AsyncConnection | None = None,
) -> AsyncGenerator[AsyncSession, None]:
    """Own a committed transaction even inside a caller's unit of work.

    External credential rotation must survive a later business rollback. A
    supplied connection also permits session advisory locks across commits
    without consuming a second pool slot while holding the lock.
    """
    await initialize_ledger_engine()
    session_factory = get_async_session_factory()
    async with session_factory(
        **({"bind": connection} if connection is not None else {})
    ) as session:
        try:
            await _apply_session_context(session)
            yield session
            await _commit_and_publish_fx(session)
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def ledger_read_snapshot_scope(
    *, reuse_existing: bool = False, readonly: bool = True
) -> AsyncGenerator[AsyncSession, None]:
    """Own a read snapshot, or explicitly participate in a caller's unit of work.

    A reused transaction retains the caller's isolation level and ownership.
    """
    existing = _unit_of_work_session.get()
    if reuse_existing and existing is not None:
        yield existing
        return

    await initialize_ledger_engine()
    session_factory = get_async_session_factory()
    async with session_factory() as session:
        try:
            await session.connection(
                execution_options={
                    "isolation_level": "REPEATABLE READ",
                    "postgresql_readonly": readonly,
                }
            )
            session.info["ledger_read_snapshot"] = True
            await _apply_session_context(session)
            with ledger_unit_of_work_scope(session):
                yield session
            if not readonly:
                await _commit_and_publish_fx(session)
        finally:
            await session.rollback()


async def get_ledger_session() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency provider for AsyncSession.
    """
    await initialize_ledger_engine()
    session_factory = get_async_session_factory()
    async with session_factory() as session:
        await _apply_session_context(session)
        yield session


async def health_check_ledger_db() -> bool:
    """Run a lightweight DB liveness probe."""
    try:
        await initialize_ledger_engine()
        async with session_scope() as session:
            await session.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("ledger_health_check_failed", error=str(exc))
        return False


async def close_ledger_engine() -> None:
    """Dispose global async engine."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("ledger_engine_closed")
