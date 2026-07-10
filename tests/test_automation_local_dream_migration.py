from __future__ import annotations

import json
from uuid import uuid4

import pytest

from vestry.automation.schema import migrate_dream_automations


@pytest.mark.asyncio
async def test_local_dream_migration_backfills_once_and_keeps_source_rows(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    memory_only_user_id = f"{user_id}-memory"
    preference_only_user_id = f"{user_id}-preference"
    async with memory._connection() as conn:
        transaction = conn.transaction()
        await transaction.start()
        try:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.rag_memory_curated (
                    id UUID PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    memory_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    source TEXT NOT NULL,
                    superseded_by UUID,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE TABLE IF NOT EXISTS memory.rag_memory_curated (
                    id UUID PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    memory_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    source TEXT NOT NULL,
                    superseded_by UUID,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                """
                INSERT INTO public.rag_memory_curated (
                    id, user_id, memory_type, title, body, source
                ) VALUES ($1, $2, 'user_profile', 'Profile', 'Body', 'test')
                """,
                uuid4(),
                user_id,
            )
            await conn.execute(
                """
                INSERT INTO memory.rag_memory_curated (
                    id, user_id, memory_type, title, body, source
                ) VALUES ($1, $2, 'user_profile', 'Profile', 'Body', 'test')
                """,
                uuid4(),
                memory_only_user_id,
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.rag_user_dream_preferences (
                    actor TEXT PRIMARY KEY,
                    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                );
                CREATE TABLE IF NOT EXISTS memory.rag_user_dream_preferences (
                    actor TEXT PRIMARY KEY,
                    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                """
                INSERT INTO public.rag_user_dream_preferences (actor, payload)
                VALUES ($1, $2::jsonb), ($3, $4::jsonb)
                ON CONFLICT (actor) DO UPDATE SET payload = EXCLUDED.payload
                """,
                user_id,
                json.dumps({"provider": "xai"}),
                preference_only_user_id,
                json.dumps({"mode": "glm-thinking"}),
            )
            await conn.execute(
                """
                INSERT INTO memory.rag_user_dream_preferences (actor, payload)
                VALUES ($1, $2::jsonb)
                ON CONFLICT (actor) DO UPDATE SET payload = EXCLUDED.payload
                """,
                user_id,
                json.dumps(
                    {"provider": "gemini", "mode": "gemini-thinking"}
                ),
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.rag_memory_dream_runs (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS public.rag_memory_dream_run_events (
                    id BIGSERIAL PRIMARY KEY,
                    run_id UUID NOT NULL REFERENCES public.rag_memory_dream_runs(id)
                        ON DELETE CASCADE
                );
                """
            )

            await migrate_dream_automations(conn)
            await migrate_dream_automations(conn)

            row = await conn.fetchrow(
                """
                SELECT status, pause_reason, schedule, execution_config, grants,
                       next_run_at
                FROM memory.automations
                WHERE user_id = $1
                  AND execution_config->>'template_id' = 'dream'
                """,
                user_id,
            )
            assert row is not None
            assert row["status"] == "paused"
            assert row["pause_reason"] == "migrated_requires_enable"
            assert row["next_run_at"] is not None
            assert json.loads(row["schedule"])["expression"] == "0 3 * * *"
            config = json.loads(row["execution_config"])
            assert config["provider"] == "gemini"
            assert config["model"] == "gemini-3.5-flash"
            grant = json.loads(row["grants"])[0]
            assert grant["actions"] == ["invoke"]
            assert grant["scope"] == {"user_id": user_id, "force": False}
            assert await conn.fetchval(
                """
                SELECT COUNT(*)
                FROM memory.automations
                WHERE user_id = $1
                  AND execution_config->>'template_id' = 'dream'
                """,
                user_id,
            ) == 1
            assert await conn.fetchval(
                """
                SELECT COUNT(*)
                FROM memory.automations
                WHERE user_id IN ($1, $2)
                  AND execution_config->>'template_id' = 'dream'
                """,
                memory_only_user_id,
                preference_only_user_id,
            ) == 2
            assert await conn.fetchval(
                "SELECT to_regclass('public.rag_memory_dream_runs')"
            ) is not None
            assert await conn.fetchval(
                "SELECT to_regclass('public.rag_memory_dream_run_events')"
            ) is not None
            assert await conn.fetchval(
                "SELECT to_regclass('public.rag_user_dream_preferences')"
            ) is not None
            assert await conn.fetchval(
                "SELECT to_regclass('memory.rag_user_dream_preferences')"
            ) is not None
        finally:
            await transaction.rollback()
