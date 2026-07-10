"""Bootstrap the first real Vestry user and adopt legacy single-tenant data."""

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import text

from vestry.application.services.users import UserService
from vestry.config import settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.ledger.db import session_scope


async def _adopt_rag_data(memory: MemoryService, *, user_id: str) -> None:
    legacy = settings.default_user_id
    async with memory._connection() as conn:
        async with conn.transaction():
            await conn.execute(
                "UPDATE rag_conversations SET user_id = $1 WHERE user_id IS NULL OR user_id = $2",
                user_id,
                legacy,
            )
            await conn.execute(
                "UPDATE rag_session_meta SET user_id = $1 WHERE user_id IS NULL OR user_id = $2",
                user_id,
                legacy,
            )
            await conn.execute(
                "UPDATE rag_interaction_feedback SET user_id = $1 WHERE user_id IS NULL OR user_id = $2",
                user_id,
                legacy,
            )
            for table in (
                "automations",
                "automation_runs",
                "automation_run_attempts",
                "rag_memory_curated",
                "rag_memory_consolidation_log",
                "rag_profile_signals",
            ):
                exists = await conn.fetchval("SELECT to_regclass($1)", table)
                if exists:
                    await conn.execute(
                        f"UPDATE {table} SET user_id = $1 WHERE user_id = $2",
                        user_id,
                        legacy,
                    )
            await conn.execute(
                "UPDATE rag_user_skill_preferences SET actor = $1 WHERE actor = $2",
                user_id,
                legacy,
            )


async def _adopt_ledger_data(*, user_id: str) -> None:
    async with session_scope() as session:
        await session.execute(
            text(
                """
                UPDATE ledgers
                SET owner_user_id = :user_id
                WHERE owner_user_id IS NULL OR owner_user_id = ''
                """
            ),
            {"user_id": user_id},
        )


async def bootstrap(username: str, password: str) -> str:
    memory = MemoryService(default_user_id=settings.default_user_id)
    service = UserService(memory)
    user = await service.get_by_username(username)
    if user is None:
        user = await service.create_user(
            username=username,
            password=password,
            is_admin=True,
        )
    await _adopt_rag_data(memory, user_id=str(user.id))
    await _adopt_ledger_data(user_id=str(user.id))
    return str(user.id)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    args = parser.parse_args()
    user_id = asyncio.run(bootstrap(args.username, args.password))
    print(f"bootstrapped user {args.username.strip().lower()} ({user_id})")


if __name__ == "__main__":
    main()
