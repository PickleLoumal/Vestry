#!/usr/bin/env python3
"""Apply the RAG runtime persistence hard cut with the database owner role."""

from __future__ import annotations

import asyncio
import os

import asyncpg

from vestry.infrastructure.rag.runtime_persistence_hardcut import (
    apply_runtime_persistence_hardcut,
)


async def _run() -> None:
    dsn = os.environ.get("SUPABASE_MIGRATION_DATABASE_URL")
    if not dsn:
        raise RuntimeError("SUPABASE_MIGRATION_DATABASE_URL is required")
    conn = await asyncpg.connect(dsn, statement_cache_size=0)
    try:
        await conn.execute("SET search_path = memory, public")
        await apply_runtime_persistence_hardcut(conn)
    finally:
        await conn.close()


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
