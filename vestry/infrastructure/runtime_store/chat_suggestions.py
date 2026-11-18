"""Owner-scoped, durable prompt generation. One row is both queue and projection.

The lease token fences late results after sleep/crash; desired and published
fingerprints distinguish pending work from a still-useful previous projection.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

CHAT_SUGGESTIONS_SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS memory;
CREATE TABLE IF NOT EXISTS memory.chat_suggestions (
    user_id TEXT PRIMARY KEY,
    desired_fingerprint TEXT NOT NULL DEFAULT '',
    published_fingerprint TEXT NOT NULL DEFAULT '',
    due_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    lease_id UUID,
    lease_expires_at TIMESTAMPTZ,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_started_at TIMESTAMPTZ,
    items JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(items) = 'array'),
    used_prompts JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(used_prompts) = 'array'),
    research JSONB,
    generated_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((lease_id IS NULL) = (lease_expires_at IS NULL))
);
ALTER TABLE memory.chat_suggestions
    ADD COLUMN IF NOT EXISTS last_started_at TIMESTAMPTZ;
ALTER TABLE memory.chat_suggestions ADD COLUMN IF NOT EXISTS preferences
    JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE memory.chat_suggestions ADD COLUMN IF NOT EXISTS manual_requested
    BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE memory.chat_suggestions ADD COLUMN IF NOT EXISTS work_fingerprint
    TEXT NOT NULL DEFAULT '';
ALTER TABLE memory.chat_suggestions ADD COLUMN IF NOT EXISTS work
    JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE memory.chat_suggestions ADD COLUMN IF NOT EXISTS failure_kind TEXT;
ALTER TABLE memory.chat_suggestions ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.chat_suggestions FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'memory'
                   AND tablename = 'chat_suggestions'
                   AND policyname = 'owner_scope') THEN
        CREATE POLICY owner_scope ON memory.chat_suggestions
        USING (user_id = current_setting('app.current_user_id', true))
        WITH CHECK (user_id = current_setting('app.current_user_id', true));
    END IF;
END $$;
"""


async def ensure_chat_suggestions_schema(conn: Any) -> None:
    await conn.execute(CHAT_SUGGESTIONS_SCHEMA_SQL)


class ChatSuggestionStore:
    def __init__(self, memory: Any) -> None:
        self.memory = memory

    @staticmethod
    async def _prune_research(conn: Any, actor: str, now: datetime) -> None:
        # Called under the queue row lock, only by its lease owner. The one
        # published batch is also the fallback; older/failed research is not
        # chat history. Keep its proofs, never another user's/session's data.
        await conn.execute(
            """DELETE FROM rag_tool_result_snapshots
               WHERE user_id = $1
                 AND session_id IN (
                   $2, $2 || ':life', $2 || ':professional', $2 || ':context')
                 AND captured_at <= $3
                 AND run_id IS DISTINCT FROM (
                   SELECT research #>> '{context,attribution,run_id}'
                   FROM memory.chat_suggestions WHERE user_id = $1)
                 AND run_id IS DISTINCT FROM (
                   SELECT work #>> '{context,research,attribution,run_id}'
                   FROM memory.chat_suggestions WHERE user_id = $1)
                 AND run_id IS DISTINCT FROM (
                   SELECT research #>> '{attribution,run_id}'
                   FROM memory.chat_suggestions WHERE user_id = $1)
                 AND run_id IS DISTINCT FROM (
                   SELECT research #>> '{life,attribution,run_id}'
                   FROM memory.chat_suggestions WHERE user_id = $1)
                 AND run_id IS DISTINCT FROM (
                   SELECT research #>> '{professional,attribution,run_id}'
                   FROM memory.chat_suggestions WHERE user_id = $1)
                 AND run_id IS DISTINCT FROM (
                   SELECT work #>> '{life,research,attribution,run_id}'
                   FROM memory.chat_suggestions WHERE user_id = $1)
                 AND run_id IS DISTINCT FROM (
                   SELECT work #>> '{professional,research,attribution,run_id}'
                   FROM memory.chat_suggestions WHERE user_id = $1)""",
            actor,
            f"chat-suggestions:{actor}",
            now,
        )

    async def invalidate_legacy_items(self, actor: str, *, now: datetime) -> bool:
        """Retire old title/long-request batches once and queue replacement."""
        async with self.memory._connection() as conn:
            return (
                await conn.fetchval(
                    """UPDATE memory.chat_suggestions
                   SET items='[]'::jsonb, desired_fingerprint='', manual_requested=TRUE,
                       due_at=$2, last_error=NULL, failure_kind=NULL, attempts=0,
                       work='{}'::jsonb, work_fingerprint=''
                   WHERE user_id=$1 AND enabled
                     AND EXISTS (SELECT 1 FROM jsonb_array_elements(items) AS item
                       WHERE item->>'title' IS DISTINCT FROM item->>'prompt'
                          OR length(item->>'prompt') > 80)
                   RETURNING TRUE""",
                    actor,
                    now,
                )
                is True
            )

    async def get(self, actor: str) -> dict[str, Any] | None:
        async with self.memory._connection() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM memory.chat_suggestions WHERE user_id = $1", actor
            )
        if row is None:
            return None
        result = dict(row)
        for key in ("items", "used_prompts", "research", "preferences", "work"):
            if isinstance(result[key], str):
                result[key] = json.loads(result[key])
        return result

    async def save_preferences(
        self,
        actor: str,
        preferences: dict,
        *,
        now: datetime,
        model_override: dict | None = None,
    ) -> None:
        async with self.memory._connection() as conn, conn.transaction():
            if model_override is not None:
                await conn.execute(
                    """INSERT INTO rag_user_model_preferences
                       (actor, payload, updated_at)
                       VALUES ($1, jsonb_build_object('version', 1, 'slots',
                         jsonb_build_object('chat_suggestions', $2::jsonb)), $3)
                       ON CONFLICT (actor) DO UPDATE SET
                         payload = jsonb_set(rag_user_model_preferences.payload,
                           '{slots}',
                           COALESCE(rag_user_model_preferences.payload->'slots',
                             '{}'::jsonb) ||
                             jsonb_build_object('chat_suggestions', $2::jsonb)),
                         updated_at = $3""",
                    actor,
                    json.dumps(model_override),
                    now,
                )
            await conn.execute(
                """INSERT INTO memory.chat_suggestions (user_id, preferences)
                   VALUES ($1, $2::jsonb)
                   ON CONFLICT (user_id) DO UPDATE SET preferences = $2::jsonb,
                     desired_fingerprint = '', lease_id = NULL, lease_expires_at = NULL,
                     due_at = COALESCE(chat_suggestions.last_started_at, $3)
                       + make_interval(hours =>
                         COALESCE(($2::jsonb->>'interval_hours')::int, 24)),
                     last_error = NULL, failure_kind=NULL, attempts=0,
                     work='{}'::jsonb, work_fingerprint='', updated_at = $3""",
                actor,
                json.dumps(preferences),
                now,
            )

    async def request_refresh(self, actor: str, *, now: datetime) -> bool:
        async with self.memory._connection() as conn:
            return (
                await conn.fetchval(
                    """UPDATE memory.chat_suggestions SET manual_requested = TRUE,
                     due_at = $2, last_error = NULL, failure_kind=NULL, attempts=0
                   WHERE user_id = $1 AND enabled
                     AND (lease_id IS NULL OR lease_expires_at <= $2)
                   RETURNING TRUE""",
                    actor,
                    now,
                )
                is True
            )

    # Automatic generation obeys the saved interval; explicit refresh bypasses
    # its cooldown while retaining the same lease and publication fencing.
    async def observe(
        self, actor: str, fingerprint: str, *, enabled: bool, now: datetime
    ) -> None:
        async with self.memory._connection() as conn:
            await conn.execute(
                """INSERT INTO memory.chat_suggestions
                   (user_id, desired_fingerprint, due_at, enabled)
                   VALUES ($1, $2, $4, $3)
                   ON CONFLICT (user_id) DO UPDATE SET
                     desired_fingerprint = EXCLUDED.desired_fingerprint,
                     enabled = EXCLUDED.enabled,
                     failure_kind = CASE
                       WHEN chat_suggestions.failure_kind='input'
                         AND chat_suggestions.desired_fingerprint <> $2 THEN NULL
                       ELSE chat_suggestions.failure_kind END,
                     attempts = CASE
                       WHEN chat_suggestions.failure_kind='input'
                         AND chat_suggestions.desired_fingerprint <> $2 THEN 0
                       ELSE chat_suggestions.attempts END,
                     due_at = CASE WHEN chat_suggestions.manual_requested THEN $4
                       WHEN chat_suggestions.desired_fingerprint <> $2
                       OR chat_suggestions.enabled IS DISTINCT FROM $3
                       THEN GREATEST(
                         $4 + interval '45 seconds',
                         COALESCE(chat_suggestions.last_started_at,
                                  chat_suggestions.generated_at)
                           + make_interval(hours =>
                           COALESCE((chat_suggestions.preferences
                                     ->>'interval_hours')::int, 24)),
                         CASE WHEN chat_suggestions.last_error IS NOT NULL
                              THEN chat_suggestions.due_at ELSE $4 END)
                       ELSE chat_suggestions.due_at END,
                     updated_at = $4
                   WHERE chat_suggestions.desired_fingerprint <> $2
                      OR chat_suggestions.enabled IS DISTINCT FROM $3""",
                actor,
                fingerprint,
                enabled,
                now,
            )

    async def claim(self, actor: str, *, now: datetime) -> UUID | None:
        token = uuid4()
        async with self.memory._connection() as conn, conn.transaction():
            claimed = await conn.fetchval(
                """UPDATE memory.chat_suggestions SET lease_id = $2,
                     lease_expires_at = $3 + interval '10 minutes',
                     attempts = attempts + 1, last_started_at = $3,
                     manual_requested = FALSE
                   WHERE user_id = $1 AND enabled AND due_at <= $3
                     AND failure_kind IS DISTINCT FROM 'input'
                     AND failure_kind IS DISTINCT FROM 'provider'
                     AND attempts < 3
                     AND (lease_id IS NULL OR lease_expires_at <= $3)
                     AND (manual_requested OR failure_kind='session' OR (
                       COALESCE((preferences->>'interval_hours')::int, 24) > 0
                       AND (COALESCE(last_started_at, generated_at) IS NULL
                            OR COALESCE(last_started_at, generated_at)
                               <= $3 - make_interval(hours =>
                             COALESCE((preferences->>'interval_hours')::int, 24)))
                       AND (desired_fingerprint <> published_fingerprint
                            OR expires_at <= $3 OR generated_at IS NULL)))
                   RETURNING lease_id""",
                actor,
                token,
                now,
            )
            if claimed is not None:
                await self._prune_research(conn, actor, now)
            return claimed

    async def publish(
        self,
        actor: str,
        token: UUID,
        fingerprint: str,
        *,
        items: list[dict],
        research: dict,
        now: datetime,
        expires_at: datetime,
    ) -> bool:
        async with self.memory._connection() as conn, conn.transaction():
            value = await conn.fetchval(
                """UPDATE memory.chat_suggestions SET items = $4::jsonb,
                     research = $5::jsonb, published_fingerprint = $3,
                     generated_at = $6, expires_at = $7, due_at = $7,
                     lease_id = NULL, lease_expires_at = NULL, attempts = 0,
                     last_error = NULL, failure_kind=NULL,
                     work='{}'::jsonb, work_fingerprint='', updated_at = $6
                   WHERE user_id = $1 AND lease_id = $2 AND lease_expires_at > $6
                     AND desired_fingerprint = $3 AND enabled
                   RETURNING user_id""",
                actor,
                token,
                fingerprint,
                json.dumps(items, ensure_ascii=False),
                json.dumps(research, ensure_ascii=False),
                now,
                expires_at,
            )
            if value is not None:
                await self._prune_research(conn, actor, now)
        return value is not None

    async def release(
        self,
        actor: str,
        token: UUID,
        *,
        now: datetime,
        error: str | None = None,
        retry_after: timedelta = timedelta(0),
        failure_kind: str | None = None,
    ) -> None:
        async with self.memory._connection() as conn, conn.transaction():
            released = await conn.fetchval(
                """UPDATE memory.chat_suggestions SET lease_id = NULL,
                     lease_expires_at = NULL,
                     attempts = CASE WHEN $5='session' THEN attempts - 1
                                     ELSE attempts END,
                     due_at = CASE WHEN $5='session' THEN $3 ELSE
                              GREATEST($3, COALESCE(last_started_at, generated_at)
                                      + make_interval(hours =>
                           COALESCE((preferences->>'interval_hours')::int, 24))) END,
                     last_error = COALESCE($4, CASE WHEN attempts >= 3 THEN
                       'Background attempt limit reached; refresh to retry' END),
                     failure_kind=$5
                   WHERE user_id = $1 AND lease_id = $2 RETURNING user_id""",
                actor,
                token,
                now + retry_after,
                error,
                failure_kind,
            )
            if released is not None:
                await self._prune_research(conn, actor, now)

    async def prepare_work(
        self, actor: str, token: UUID, fingerprint: str, *, now: datetime
    ) -> dict:
        async with self.memory._connection() as conn:
            value = await conn.fetchval(
                """UPDATE memory.chat_suggestions SET
                   work=CASE WHEN work_fingerprint=$3 THEN work ELSE '{}'::jsonb END,
                   work_fingerprint=$3
                   WHERE user_id=$1 AND lease_id=$2 AND lease_expires_at>$4
                     AND desired_fingerprint=$3 AND enabled
                   RETURNING work""",
                actor,
                token,
                fingerprint,
                now,
            )
        if value is None:
            raise RuntimeError("Suggestion lease or source version changed")
        return json.loads(value) if isinstance(value, str) else value

    async def save_work(
        self,
        actor: str,
        token: UUID,
        fingerprint: str,
        stage: str,
        value: dict,
        *,
        now: datetime,
    ) -> None:
        async with self.memory._connection() as conn:
            saved = await conn.fetchval(
                """UPDATE memory.chat_suggestions
                   SET work=jsonb_set(work, ARRAY[$4]::text[], $5::jsonb)
                   WHERE user_id=$1 AND lease_id=$2 AND lease_expires_at>$6
                     AND desired_fingerprint=$3 AND work_fingerprint=$3 AND enabled
                   RETURNING TRUE""",
                actor,
                token,
                fingerprint,
                stage,
                json.dumps(value, ensure_ascii=False, default=str),
                now,
            )
        if not saved:
            raise RuntimeError("Suggestion lease or source version changed")

    async def consume(self, actor: str, selected: dict, *, now: datetime) -> bool:
        item_id = selected["id"]
        async with self.memory._connection() as conn, conn.transaction():
            row = await conn.fetchrow(
                "SELECT items, used_prompts FROM memory.chat_suggestions "
                "WHERE user_id = $1 FOR UPDATE",
                actor,
            )
            if row is None:
                return False
            items = self.memory._parse_jsonb(row["items"])
            used = self.memory._parse_jsonb(row["used_prompts"])
            if any(item["id"] == item_id for item in used):
                return True
            # A page keeps its batch stable while newer research may publish.
            # Record the exact question actually sent, even from an older batch.
            used = [item for item in used if item["id"] != item_id]
            used.append({**selected, "sent_at": now.isoformat()})
            await conn.execute(
                """UPDATE memory.chat_suggestions SET used_prompts = $2::jsonb,
                     items = $3::jsonb, desired_fingerprint = '',
                     due_at = GREATEST($4, COALESCE(last_started_at, generated_at)
                                      + make_interval(hours =>
                           COALESCE((preferences->>'interval_hours')::int, 24)))
                   WHERE user_id = $1""",
                actor,
                json.dumps(used[-40:], ensure_ascii=False),
                json.dumps(
                    [item for item in items if item["id"] != item_id],
                    ensure_ascii=False,
                ),
                now + timedelta(minutes=5),
            )
        return True
