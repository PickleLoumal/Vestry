"""
Async PostgreSQL database management for self-hosted ledger.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from vestry.config import settings
from vestry.logging import get_logger

logger = get_logger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_engine_lock = asyncio.Lock()


def _normalize_ledger_dsn(raw_dsn: str) -> str:
    """Ensure DSN uses SQLAlchemy asyncpg dialect."""
    dsn = raw_dsn.strip()
    if dsn.startswith("postgresql://"):
        return dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
    if dsn.startswith("postgres://"):
        return dsn.replace("postgres://", "postgresql+asyncpg://", 1)
    return dsn


async def initialize_ledger_engine() -> AsyncEngine:
    """Create the async engine/session factory once and reuse globally.

    Also ensures all tables exist (auto-create via metadata.create_all).
    """
    global _engine, _session_factory

    if _engine is not None and _session_factory is not None:
        return _engine

    async with _engine_lock:
        if _engine is not None and _session_factory is not None:
            return _engine

        dsn = _normalize_ledger_dsn(settings.ledger_db_dsn)
        _engine = create_async_engine(
            dsn,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
        )
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

        # Auto-create tables if they don't exist (safe with checkfirst=True)
        from vestry.ledger.models import Base

        async with _engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("ledger_tables_ensured")

        logger.info("ledger_engine_initialized")
        return _engine


def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return initialized async session factory."""
    if _session_factory is None:
        msg = "Ledger engine is not initialized. Call initialize_ledger_engine() first."
        raise RuntimeError(msg)
    return _session_factory


@asynccontextmanager
async def session_scope() -> AsyncGenerator[AsyncSession, None]:
    """
    Provide an async session with automatic transaction handling.
    """
    await initialize_ledger_engine()
    session_factory = get_async_session_factory()
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_ledger_session() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency provider for AsyncSession.
    """
    await initialize_ledger_engine()
    session_factory = get_async_session_factory()
    async with session_factory() as session:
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
