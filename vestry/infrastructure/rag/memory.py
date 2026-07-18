"""
Memory Service for conversation history.

Provides conversation memory backed by the rag_conversations table,
enabling both session-based and semantic retrieval of past interactions.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

import asyncpg

from vestry.config import get_settings
from vestry.infrastructure.rag.embeddings import VoyageEmbeddingFunction
from vestry.infrastructure.rag.models import (
    CuratedMemory,
    Interaction,
    MemoryContext,
    MemoryEntity,
    SessionDigest,
)
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.logging import get_logger
from vestry.runtime.answer_parts import normalize_analysis_parts_json
from vestry.runtime.chat_run_events import ATTENTION_RUNTIME_EVENTS

if TYPE_CHECKING:
    from vestry.infrastructure.rag.curated import CuratedMemoryService

logger = get_logger(__name__)
INTERACTION_FEEDBACK_UPVOTE_BOOST = 0.08
INTERACTION_FEEDBACK_DOWNVOTE_PENALTY = 0.20
_AUTOMATION_TITLE_SUFFIX_PATTERN = (
    r"([[:space:]]*·[[:space:]]*[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"[[:space:]]+[0-9]{2}:[0-9]{2}[[:space:]]+HKT)?"
    r"[[:space:]]*·[[:space:]]*Attempt[[:space:]]+[0-9]+[[:space:]]*$"
)


class ToolContinuationResolutionConflict(RuntimeError):
    """A pending continuation already has a different immutable decision."""

    def __init__(self, *, session_id: str, call_id: str) -> None:
        self.session_id = session_id
        self.call_id = call_id
        super().__init__(
            "Tool continuation already has a different first-write-wins decision"
        )


def apply_interaction_feedback_score(
    similarity: float,
    feedback_vote: int | None,
) -> float:
    """Apply bounded user-feedback weighting to a raw retrieval similarity score."""
    delta = 0.0
    if feedback_vote == 1:
        delta = INTERACTION_FEEDBACK_UPVOTE_BOOST
    elif feedback_vote == -1:
        delta = -INTERACTION_FEEDBACK_DOWNVOTE_PENALTY
    return round(max(0.0, min(1.0, float(similarity) + delta)), 6)


def _is_chat_turn_kind(kind: str | None) -> bool:
    return kind in {None, "", "chat_turn"}


def _filter_chat_turn_interactions(
    interactions: list[Interaction],
) -> list[Interaction]:
    return [
        interaction
        for interaction in interactions
        if _is_chat_turn_kind(interaction.interaction_kind)
    ]


def _is_answered_ask_user_question_interaction(interaction: Interaction) -> bool:
    if interaction.interaction_kind != "tool_permission_decision":
        return False

    metadata = interaction.interaction_metadata
    if not isinstance(metadata, dict):
        return False
    if metadata.get("tool_name") != "ask_user_question":
        return False

    decision = metadata.get("decision")
    approved = metadata.get("approved")
    if decision not in {None, "", "allow"} and approved is not True:
        return False

    tool_permissions = interaction.tool_permissions
    if not isinstance(tool_permissions, list):
        return True

    for permission in tool_permissions:
        if not isinstance(permission, dict):
            continue
        if permission.get("tool_name") != "ask_user_question":
            continue
        arguments = permission.get("arguments")
        if not isinstance(arguments, dict):
            continue
        questions = arguments.get("questions")
        answers = arguments.get("answers")
        if not isinstance(questions, list) or not questions:
            continue
        if not isinstance(answers, dict):
            continue
        if any(isinstance(value, str) and value.strip() for value in answers.values()):
            return True
    return False


def _filter_session_context_interactions(
    interactions: list[Interaction],
) -> list[Interaction]:
    return [
        interaction
        for interaction in interactions
        if _is_chat_turn_kind(interaction.interaction_kind)
        or _is_answered_ask_user_question_interaction(interaction)
    ]


# gen_random_uuid() is core since PG13; pgcrypto is created only when the
# server actually ships it (the embedded pgembed PostgreSQL 17 does not).
_PGCRYPTO_IF_AVAILABLE_SQL = """
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_available_extensions WHERE name = 'pgcrypto'
    ) THEN
        CREATE EXTENSION IF NOT EXISTS pgcrypto;
    END IF;
END
$$;
"""


class MemoryService:
    """
    Conversation memory backed by rag_conversations table.

    Provides two retrieval strategies:
    1. Session-based: Exact match on session_id for current conversation context
    2. Semantic: Vector similarity search across all sessions for similar queries

    Usage:
        memory = MemoryService()
        await memory.initialize()

        # Store an interaction
        await memory.store_interaction(interaction)

        # Retrieve context for a new query
        context = await memory.retrieve_context(session_id, query)

        # Cleanup
        await memory.close()
    """

    def __init__(
        self,
        dsn: str | None = None,
        use_voyage_embeddings: bool = True,
        use_tiered_memory: bool | None = None,
        *,
        curated: CuratedMemoryService | None = None,
        use_curated_memory: bool | None = None,
        default_user_id: str = "default",
    ) -> None:
        """
        Initialize the MemoryService.

        Args:
            dsn: PostgreSQL connection string. Defaults to settings.rag_dsn
            use_voyage_embeddings: Whether to use Voyage AI for embeddings
            use_tiered_memory: Enable three-tier memory. Defaults to config value.
            curated: Optional ``CuratedMemoryService`` providing the agent-
                authored fourth memory tier. When ``None`` (default), the
                curated layer is disabled and ``MemoryContext.curated_memories``
                stays empty — preserves all pre-PR2 behavior.
            use_curated_memory: Enable creation of ``rag_memory_curated`` table
                during ``_create_tiered_tables_if_needed``. Defaults to config
                value. Opt-in is required even when ``curated`` is provided so
                deployments can roll out the table separately from wiring.
            default_user_id: Single-tenant deployments pass a constant user
                key here. Plumbed through to curated retrieval until per-user
                identity is wired from auth (post-PR2).
        """
        settings = get_settings()
        self._dsn = dsn or settings.rag_dsn
        self._embedding_dim = settings.rag_embedding_dim
        self._use_tiered = (
            use_tiered_memory if use_tiered_memory is not None else settings.use_tiered_memory
        )
        self._use_curated = (
            use_curated_memory
            if use_curated_memory is not None
            else getattr(settings, "use_curated_memory", False)
        )
        self._curated = curated
        self._default_user_id = default_user_id
        self._schema_bootstrap_enabled = settings.memory_schema_bootstrap_enabled

        if use_voyage_embeddings and settings.voyage_api_key:
            self._embedder = VoyageEmbeddingFunction()
        else:
            self._embedder = None
            logger.warning("memory_service_no_embedder", reason="voyage_api_key_not_configured")

        self._pool: asyncpg.Pool | None = None
        self._table_ensured: bool = False
        self._tiered_tables_ensured: bool = False

    async def initialize(self) -> None:
        """
        Initialize the database connection pool and create table if needed.

        Call this once at application startup.
        """
        await self._ensure_pool()
        # Table will be created on first connection use via _connection()
        logger.info("memory_service_initialized", dsn=self._dsn.split("@")[-1])

    async def _create_table_if_needed(self, conn: asyncpg.Connection) -> None:
        """Create the rag_conversations table if it doesn't exist."""
        # Enable pgvector extension
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await conn.execute(_PGCRYPTO_IF_AVAILABLE_SQL)

        # Create conversations table
        await conn.execute(f"""
            CREATE TABLE IF NOT EXISTS rag_conversations (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                session_id TEXT NOT NULL,
                parent_interaction_id TEXT,
                branch_id TEXT,
                branch_origin_id TEXT,
                query TEXT NOT NULL,
                response_summary TEXT NOT NULL,
                tools_used TEXT[] DEFAULT '{{}}',
                output_schema TEXT,
                markdown TEXT,
                source_urls TEXT[],
                thinking_steps JSONB,
                thinking_start_ms BIGINT,
                interaction_kind TEXT,
                interaction_metadata JSONB,
                approvals JSONB,
                tool_permissions JSONB,
                parts JSONB,
                verified_claims JSONB,
                embedding vector({self._embedding_dim}),
                success BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS user_id TEXT
        """)

        # Migration: Add markdown column
        await conn.execute("""
            ALTER TABLE rag_conversations 
            ADD COLUMN IF NOT EXISTS markdown TEXT
        """)

        # Migration: Add source_urls column
        await conn.execute("""
            ALTER TABLE rag_conversations 
            ADD COLUMN IF NOT EXISTS source_urls TEXT[]
        """)

        # Migration: Add thinking_steps column
        await conn.execute("""
            ALTER TABLE rag_conversations 
            ADD COLUMN IF NOT EXISTS thinking_steps JSONB
        """)

        # Migration: Add thinking_start_ms column
        await conn.execute("""
            ALTER TABLE rag_conversations 
            ADD COLUMN IF NOT EXISTS thinking_start_ms BIGINT
        """)

        # Migration: Add references column for citation provenance
        # Note: "references" must be quoted as it's a PostgreSQL reserved keyword
        await conn.execute("""
            ALTER TABLE rag_conversations 
            ADD COLUMN IF NOT EXISTS "references" JSONB
        """)

        # Migration: Add formulas column for Quant calculations
        await conn.execute("""
            ALTER TABLE rag_conversations 
            ADD COLUMN IF NOT EXISTS formulas JSONB
        """)

        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS parts JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS document JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS facts JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS verified_claims JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS formula_fact_ids JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS stream_version TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS markdown_compat TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS approvals JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS interaction_kind TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS interaction_metadata JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS tool_permissions JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS reasoning_text TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS parent_interaction_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS branch_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS branch_origin_id TEXT
        """)

        # Create indexes
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_session
            ON rag_conversations (session_id)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_user_session
            ON rag_conversations (user_id, session_id)
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_created
            ON rag_conversations (created_at DESC)
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_session_created
            ON rag_conversations (session_id, created_at DESC)
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_session_meta (
                session_id TEXT PRIMARY KEY,
                user_id TEXT,
                title TEXT NOT NULL,
                active_branch_id TEXT,
                active_tip_interaction_id TEXT,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS user_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS active_branch_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS active_tip_interaction_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS title_status TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS title_source TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS title_error TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS title_updated_at TIMESTAMPTZ
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS source_kind TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS automation_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS automation_name TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS automation_run_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS automation_attempt_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS is_pinned BOOLEAN NOT NULL DEFAULT FALSE
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_session_meta_owner_archive
            ON rag_session_meta (user_id, archived_at)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_session_meta_owner_pinned
            ON rag_session_meta (user_id, updated_at DESC)
            WHERE is_pinned = TRUE AND archived_at IS NULL
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_tool_continuations (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                call_id TEXT NOT NULL,
                run_id TEXT,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'resolved', 'claimed', 'completed')),
                snapshot JSONB NOT NULL,
                version BIGINT NOT NULL DEFAULT 1 CHECK (version > 0),
                decision_id UUID,
                resolved_at TIMESTAMPTZ,
                lease_id UUID,
                lease_expires_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id, call_id)
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_tool_continuations
            ADD COLUMN IF NOT EXISTS decision_id UUID
        """)
        await conn.execute("""
            ALTER TABLE rag_tool_continuations
            ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tool_continuations_pending
            ON rag_tool_continuations (
                user_id, session_id, status, updated_at DESC
            )
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_tool_continuations_decision_id
            ON rag_tool_continuations (decision_id)
            WHERE decision_id IS NOT NULL
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_user_skill_preferences (
                actor TEXT PRIMARY KEY,
                payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_user_model_preferences (
                actor TEXT PRIMARY KEY,
                payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        await conn.execute(_PGCRYPTO_IF_AVAILABLE_SQL)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_dream_profile_blocks (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                current_revision_id UUID,
                content_markdown TEXT NOT NULL DEFAULT '',
                source TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_dream_profile_revisions (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id TEXT NOT NULL,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                base_revision_id UUID,
                content_before TEXT NOT NULL DEFAULT '',
                content_after TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'rag_dream_profile_blocks'
                      AND column_name = 'rendered_markdown'
                ) AND NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'rag_dream_profile_blocks'
                      AND column_name = 'content_markdown'
                ) THEN
                    ALTER TABLE rag_dream_profile_blocks
                    RENAME COLUMN rendered_markdown TO content_markdown;
                END IF;

                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'rag_dream_profile_revisions'
                      AND column_name = 'rendered_before'
                ) AND NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'rag_dream_profile_revisions'
                      AND column_name = 'content_before'
                ) THEN
                    ALTER TABLE rag_dream_profile_revisions
                    RENAME COLUMN rendered_before TO content_before;
                END IF;

                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'rag_dream_profile_revisions'
                      AND column_name = 'rendered_after'
                ) AND NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'rag_dream_profile_revisions'
                      AND column_name = 'content_after'
                ) THEN
                    ALTER TABLE rag_dream_profile_revisions
                    RENAME COLUMN rendered_after TO content_after;
                END IF;
            END
            $$;

            ALTER TABLE rag_dream_profile_blocks
                DROP COLUMN IF EXISTS sections;
            ALTER TABLE rag_dream_profile_revisions
                DROP COLUMN IF EXISTS sections_before,
                DROP COLUMN IF EXISTS sections_after,
                DROP COLUMN IF EXISTS patches;
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_dream_profile_revisions_user_created
            ON rag_dream_profile_revisions (user_id, created_at DESC)
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_interaction_feedback (
                interaction_id TEXT PRIMARY KEY REFERENCES rag_conversations(id)
                    ON DELETE CASCADE,
                user_id TEXT,
                session_id TEXT NOT NULL,
                actor TEXT NOT NULL,
                vote SMALLINT NOT NULL CHECK (vote IN (-1, 1)),
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_interaction_feedback
            ADD COLUMN IF NOT EXISTS user_id TEXT
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_interaction_feedback_session
            ON rag_interaction_feedback (session_id)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_interaction_feedback_user_session
            ON rag_interaction_feedback (user_id, session_id)
        """)

        # VES-168 unified event-sourced base for the WS session actor.
        # ``item_kind`` is a superset discriminator (Codex RolloutItem superset):
        # UI events, model-visible response items, and context checkpoints share
        # one session-ordered rollout while keeping run-local seq namespaces per
        # kind. ``global_seq`` (BIGSERIAL) gives a
        # session-monotonic cursor for ``after_seq`` replay, while ``seq``
        # mirrors the run-scoped ``RuntimeEventBase.sequence``.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_run_events (
                global_seq BIGSERIAL PRIMARY KEY,
                run_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                user_id TEXT,
                seq INTEGER NOT NULL,
                item_kind TEXT NOT NULL DEFAULT 'emitted_event',
                event JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (run_id, item_kind, seq)
            )
        """)
        await conn.execute("""
            ALTER TABLE chat_run_events
            ADD COLUMN IF NOT EXISTS user_id TEXT
        """)
        await conn.execute("""
            ALTER TABLE chat_run_events
            DROP CONSTRAINT IF EXISTS chat_run_events_run_id_seq_key
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_run_events_run_kind_seq
            ON chat_run_events (run_id, item_kind, seq)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_run_events_session_seq
            ON chat_run_events (session_id, global_seq)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_run_events_user_session_seq
            ON chat_run_events (user_id, session_id, global_seq)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_run_events_session_created
            ON chat_run_events (session_id, created_at)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_run_events_run
            ON chat_run_events (run_id, seq)
        """)

        # A read state is a per-user consumer cursor over the durable session
        # event log. Keep it separate from rag_session_meta so lifecycle/title
        # writes cannot accidentally advance what the user has actually seen.
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_session_meta_owner_session_unique
            ON rag_session_meta (user_id, session_id)
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_session_read_cursors (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                last_read_global_seq BIGINT NOT NULL DEFAULT 0
                    CHECK (last_read_global_seq >= 0),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id),
                CONSTRAINT chat_session_read_cursors_owner_session_fkey
                    FOREIGN KEY (user_id, session_id)
                    REFERENCES rag_session_meta (user_id, session_id)
                    ON DELETE CASCADE
            )
        """)
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_constraint
                    WHERE conname = 'chat_session_read_cursors_owner_session_fkey'
                      AND conrelid = 'chat_session_read_cursors'::regclass
                ) THEN
                    ALTER TABLE chat_session_read_cursors
                    ADD CONSTRAINT chat_session_read_cursors_owner_session_fkey
                    FOREIGN KEY (user_id, session_id)
                    REFERENCES rag_session_meta (user_id, session_id)
                    ON DELETE CASCADE;
                END IF;
            END
            $$
        """)
        # Existing sessions predate read cursors. Seed them at their current
        # attention cursor once so enabling this capability does not turn the
        # entire historical session list unread. register_session creates a
        # zero cursor for every new session, so this backfill cannot advance
        # unread work after a service restart.
        await conn.execute("""
            INSERT INTO chat_session_read_cursors (
                user_id, session_id, last_read_global_seq, updated_at
            )
            SELECT
                meta.user_id,
                meta.session_id,
                COALESCE(
                    MAX(events.global_seq) FILTER (
                        WHERE events.item_kind = 'emitted_event'
                          AND events.event->>'event' = ANY($1::text[])
                    ),
                    0
                ),
                NOW()
            FROM rag_session_meta AS meta
            LEFT JOIN chat_run_events AS events
              ON events.session_id = meta.session_id
             AND events.user_id = meta.user_id
            WHERE meta.user_id IS NOT NULL
            GROUP BY meta.user_id, meta.session_id
            ON CONFLICT (user_id, session_id) DO NOTHING
        """, sorted(ATTENTION_RUNTIME_EVENTS))

        # Local/desktop MemoryService startup owns the dynamic memory schema.
        # Cloud/Supabase deployments disable this path and use the checked-in
        # migration instead, keeping both installation modes aligned.
        from vestry.automation.schema import ensure_automation_schema

        await ensure_automation_schema(conn)

        logger.debug("rag_conversations_table_ensured")

    async def _create_tiered_tables_if_needed(self, conn: asyncpg.Connection) -> None:
        """Create the three tiered memory tables if they don't exist."""
        dim = self._embedding_dim

        # ── rag_memory_short: short-term raw interactions (7-day TTL) ──
        await conn.execute(f"""
            CREATE TABLE IF NOT EXISTS rag_memory_short (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                query TEXT NOT NULL,
                response_summary TEXT NOT NULL,
                tools_used TEXT[] DEFAULT '{{}}',
                output_schema TEXT,
                markdown TEXT,
                source_urls TEXT[],
                thinking_steps JSONB,
                thinking_start_ms BIGINT,
                interaction_kind TEXT,
                interaction_metadata JSONB,
                approvals JSONB,
                tool_permissions JSONB,
                "references" JSONB,
                formulas JSONB,
                parts JSONB,
                verified_claims JSONB,
                embedding vector({dim}),
                success BOOLEAN DEFAULT TRUE,
                importance_weight REAL DEFAULT 1.0,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                expires_at TIMESTAMPTZ DEFAULT (NOW() + INTERVAL '7 days')
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_short_session
            ON rag_memory_short (session_id)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_short_session_created
            ON rag_memory_short (session_id, created_at DESC)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_short_created
            ON rag_memory_short (created_at DESC)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_short_expires
            ON rag_memory_short (expires_at)
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS approvals JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS interaction_kind TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS interaction_metadata JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS tool_permissions JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS reasoning_text TEXT
        """)

        # ── rag_memory_long: LLM-compressed session digests ──
        await conn.execute(f"""
            CREATE TABLE IF NOT EXISTS rag_memory_long (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                summary TEXT NOT NULL,
                key_insights TEXT[] DEFAULT '{{}}',
                tools_used TEXT[] DEFAULT '{{}}',
                entities_extracted TEXT[] DEFAULT '{{}}',
                emotional_tone TEXT,
                interaction_count INTEGER DEFAULT 0,
                query_themes TEXT[] DEFAULT '{{}}',
                tool_runtime_state JSONB,
                embedding vector({dim}),
                importance_weight REAL DEFAULT 1.0,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                session_start TIMESTAMPTZ,
                session_end TIMESTAMPTZ
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_long_session
            ON rag_memory_long (session_id)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_long_created
            ON rag_memory_long (created_at DESC)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_long_themes
            ON rag_memory_long USING GIN (query_themes)
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_long
            ADD COLUMN IF NOT EXISTS tool_runtime_state JSONB
        """)

        # ── rag_memory_entity: structured financial entities ──
        await conn.execute(f"""
            CREATE TABLE IF NOT EXISTS rag_memory_entity (
                id TEXT PRIMARY KEY,
                entity_name TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_value TEXT,
                entity_value_numeric DOUBLE PRECISION,
                source_type TEXT NOT NULL,
                source_session_id TEXT,
                source_interaction_id TEXT,
                confidence REAL NOT NULL DEFAULT 0.5,
                corroboration_count INTEGER DEFAULT 1,
                tags TEXT[] DEFAULT '{{}}',
                metadata JSONB DEFAULT '{{}}',
                embedding vector({dim}),
                first_seen_at TIMESTAMPTZ DEFAULT NOW(),
                last_seen_at TIMESTAMPTZ DEFAULT NOW(),
                superseded_by TEXT
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_entity_name
            ON rag_memory_entity (entity_name)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_entity_type
            ON rag_memory_entity (entity_type)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_entity_source
            ON rag_memory_entity (source_type)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_entity_confidence
            ON rag_memory_entity (confidence DESC)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_entity_last_seen
            ON rag_memory_entity (last_seen_at DESC)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_entity_name_type
            ON rag_memory_entity (entity_name, entity_type)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_entity_tags
            ON rag_memory_entity USING GIN (tags)
        """)

        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS parts JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS document JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS facts JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS verified_claims JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS formula_fact_ids JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS stream_version TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS markdown_compat TEXT
        """)

        if self._use_curated:
            await self._create_curated_table_if_needed(conn)

        logger.debug("rag_tiered_tables_ensured")

    async def _create_curated_table_if_needed(
        self, conn: asyncpg.Connection
    ) -> None:
        """Create the agent-curated memory table (PR2).

        The table stores agent-authored memories that survive across sessions
        — see ``vestry.orchestrator.prompts.memory_taxonomy`` for the type
        taxonomy and writing rules. ``superseded_by`` mirrors the supersedence
        pattern already used by ``rag_memory_entity`` so entries can be
        chained-updated without losing history.
        """
        dim = self._embedding_dim
        await conn.execute(_PGCRYPTO_IF_AVAILABLE_SQL)
        await conn.execute(f"""
            CREATE TABLE IF NOT EXISTS rag_memory_curated (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id TEXT NOT NULL,
                memory_type TEXT NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                embedding vector({dim}),
                source TEXT NOT NULL,
                source_session_id TEXT,
                confidence REAL NOT NULL DEFAULT 0.8,
                superseded_by UUID REFERENCES rag_memory_curated(id) ON DELETE SET NULL,
                last_referenced_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_curated_user_type
            ON rag_memory_curated (user_id, memory_type)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_curated_user_active
            ON rag_memory_curated (user_id)
            WHERE superseded_by IS NULL
        """)
        # HNSW index needs an HNSW-capable pgvector build; fall back to ivfflat
        # if the binding rejects HNSW (pre-0.5 deployments).
        try:
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_curated_embedding
                ON rag_memory_curated USING hnsw (embedding vector_cosine_ops)
            """)
        except Exception as exc:  # pragma: no cover - depends on pgvector build
            logger.warning(
                "curated_hnsw_index_unavailable",
                error=str(exc),
                fallback="ivfflat",
            )
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_curated_embedding
                ON rag_memory_curated USING ivfflat (embedding vector_cosine_ops)
            """)
        logger.debug("rag_memory_curated_table_ensured")

    async def close(self) -> None:
        """Close the connection pool."""
        if self._pool:
            await self._pool.close()
            self._pool = None
            logger.info("memory_service_closed")

    @asynccontextmanager
    async def _connection(self) -> AsyncGenerator[asyncpg.Connection, None]:
        """Get a connection from the pool, ensuring table exists on first use."""
        await self._ensure_pool()
        if not self._schema_bootstrap_enabled:
            self._table_ensured = True
            self._tiered_tables_ensured = True
        if not self._table_ensured:
            async with self._pool.acquire() as conn:  # type: ignore[union-attr]
                await self._create_table_if_needed(conn)
            self._table_ensured = True
        if self._use_tiered and not self._tiered_tables_ensured:
            async with self._pool.acquire() as conn:  # type: ignore[union-attr]
                await self._create_tiered_tables_if_needed(conn)
            self._tiered_tables_ensured = True
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            owner_user_id = get_ledger_owner_user_id()
            if owner_user_id:
                async with conn.transaction():
                    await conn.execute(
                        "SELECT set_config('app.current_user_id', $1, true)",
                        owner_user_id,
                    )
                    yield conn
            else:
                yield conn

    async def _ensure_pool(self) -> None:
        """Ensure connection pool is created.

        ``statement_cache_size`` is resolved from the active RAG profile
        (``settings.rag_statement_cache_size``). Cloud mode → 0 (Supabase
        transaction-mode pooler rotates physical PG connections per
        transaction, so cached prepared statements silently break the next
        call). Local mode → None (asyncpg default; safe against a normal
        Postgres connection). Custom mode → 0 to preserve the pre-profile
        behavior unless ``RAG_DB_STATEMENT_CACHE_SIZE`` overrides it.
        """
        if self._pool is None:
            pool_kwargs: dict[str, int | None] = {}
            cache_size = get_settings().rag_statement_cache_size
            if cache_size is not None:
                pool_kwargs["statement_cache_size"] = cache_size
            self._pool = await asyncpg.create_pool(
                self._dsn,
                min_size=1,
                max_size=5,
                command_timeout=30,
                **pool_kwargs,
            )

    @staticmethod
    def _parse_jsonb(value: Any) -> Any | None:
        """Parse JSONB values returned by asyncpg safely."""
        if value is None:
            return None
        if isinstance(value, (dict, list)):
            return value
        if isinstance(value, str):
            import json as json_lib
            try:
                return json_lib.loads(value)
            except (json_lib.JSONDecodeError, TypeError):
                return None
        return None

    @staticmethod
    def _document_from_jsonb(value: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
        raw = MemoryService._parse_jsonb(value)
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, list):
            out = [x for x in raw if isinstance(x, dict)]
            return out
        return None

    @staticmethod
    def _parts_list_from_jsonb(value: Any) -> list[dict[str, Any]] | None:
        raw = MemoryService._parse_jsonb(value)
        return normalize_analysis_parts_json(raw)

    @staticmethod
    def _legacy_document_to_parts(value: Any) -> list[dict[str, Any]] | None:
        raw = MemoryService._parse_jsonb(value)
        if not isinstance(raw, dict):
            return None

        blocks = raw.get("blocks")
        if not isinstance(blocks, list):
            return None

        parts: list[dict[str, Any]] = []
        previous_block_type: str | None = None

        for block in blocks:
            if not isinstance(block, dict):
                continue

            block_parts = block.get("parts")
            if not isinstance(block_parts, list):
                continue

            block_type = block.get("type")
            next_parts: list[dict[str, Any]] = []

            if block_type == "heading":
                next_parts.append({"type": "text", "text": "## "})
            elif block_type == "bullet_item":
                next_parts.append({"type": "text", "text": "- "})

            for part in block_parts:
                if not isinstance(part, dict):
                    continue

                if part.get("kind") == "text" and isinstance(part.get("text"), str):
                    next_parts.append({"type": "text", "text": part["text"]})
                    continue

                if part.get("kind") == "fact_ref" and isinstance(part.get("fact_id"), str):
                    fact_id = part["fact_id"].strip()
                    if fact_id:
                        next_parts.append({"type": "ref", "fact_id": fact_id})

            if not next_parts:
                continue

            if parts:
                separator = "\n" if block_type == "bullet_item" and previous_block_type == "bullet_item" else "\n\n"
                parts.append({"type": "text", "text": separator})

            parts.extend(next_parts)
            previous_block_type = str(block_type) if isinstance(block_type, str) else None

        return MemoryService._parts_list_from_jsonb(parts)

    @staticmethod
    def _canonical_parts(
        *,
        parts: Any,
        document: Any,
        markdown_compat: str | None,
        markdown: str | None,
    ) -> list[dict[str, Any]]:
        canonical_parts = MemoryService._parts_list_from_jsonb(parts)
        if canonical_parts is not None:
            return canonical_parts

        document_parts = MemoryService._parts_list_from_jsonb(document)
        if document_parts is not None:
            return document_parts

        legacy_document_parts = MemoryService._legacy_document_to_parts(document)
        if legacy_document_parts is not None:
            return legacy_document_parts

        text = markdown_compat if isinstance(markdown_compat, str) and markdown_compat.strip() else markdown
        if isinstance(text, str) and text.strip():
            return [{"type": "text", "text": text}]

        return []

    @staticmethod
    def _facts_list_from_jsonb(value: Any) -> list[dict[str, Any]] | None:
        raw = MemoryService._parse_jsonb(value)
        if raw is None:
            return None
        if not isinstance(raw, list):
            return None
        out = [x for x in raw if isinstance(x, dict)]
        return out

    @staticmethod
    def _verified_claims_list_from_jsonb(value: Any) -> list[dict[str, Any]] | None:
        raw = MemoryService._parse_jsonb(value)
        if raw is None:
            return None
        if not isinstance(raw, list):
            return None
        return [x for x in raw if isinstance(x, dict)]

    @staticmethod
    def _formula_fact_ids_from_jsonb(value: Any) -> dict[str, list[str]] | None:
        raw = MemoryService._parse_jsonb(value)
        if raw is None or not isinstance(raw, dict):
            return None
        out: dict[str, list[str]] = {}
        for k, v in raw.items():
            if isinstance(v, list):
                out[str(k)] = [str(x) for x in v]
            else:
                out[str(k)] = []
        return out

    async def _maybe_backfill_parts(
        self,
        conn: asyncpg.Connection,
        *,
        table_name: str,
        interaction_id: str,
        existing_parts: Any,
        canonical_parts: list[dict[str, Any]],
    ) -> None:
        if existing_parts is not None:
            return

        import json as json_lib

        await conn.execute(
            f"""
            UPDATE {table_name}
            SET parts = $2::jsonb
            WHERE id = $1 AND parts IS NULL
            """,
            interaction_id,
            json_lib.dumps(canonical_parts),
        )

    async def _ensure_legacy_branch_links(
        self,
        conn: asyncpg.Connection,
        *,
        session_id: str,
    ) -> str | None:
        """Seed branch links for pre-branching rows in a session."""
        legacy_branch_id = f"branch-legacy-{session_id}"
        await conn.execute(
            """
            WITH ordered AS (
                SELECT
                    id,
                    LAG(id) OVER (ORDER BY created_at ASC, id ASC) AS parent_id
                FROM rag_conversations
                WHERE session_id = $1
            )
            UPDATE rag_conversations AS c
            SET
                parent_interaction_id = COALESCE(c.parent_interaction_id, ordered.parent_id),
                branch_id = COALESCE(c.branch_id, $2)
            FROM ordered
            WHERE c.session_id = $1
              AND c.id = ordered.id
              AND (c.branch_id IS NULL OR c.parent_interaction_id IS NULL)
            """,
            session_id,
            legacy_branch_id,
        )
        return await conn.fetchval(
            """
            SELECT id
            FROM rag_conversations
            WHERE session_id = $1
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            session_id,
        )

    def _interaction_from_rag_conversation_row(
        self,
        row: Any,
        *,
        similarity: float | None = None,
    ) -> Interaction:
        """Build Interaction from a rag_conversations row (shared read shape)."""
        thinking_steps = self._parse_jsonb(row["thinking_steps"])
        references = self._parse_jsonb(row["references"])
        formulas = self._parse_jsonb(row["formulas"])
        approvals = self._parse_jsonb(row.get("approvals"))
        tool_permissions = self._parse_jsonb(row.get("tool_permissions"))
        interaction_metadata = self._parse_jsonb(row.get("interaction_metadata"))
        parts = self._canonical_parts(
            parts=row.get("parts"),
            document=row.get("document"),
            markdown_compat=row.get("markdown_compat"),
            markdown=row.get("markdown"),
        )
        return Interaction(
            interaction_id=row["id"],
            session_id=row["session_id"],
            parent_interaction_id=row.get("parent_interaction_id"),
            branch_id=row.get("branch_id"),
            branch_origin_id=row.get("branch_origin_id"),
            query=row["query"],
            response_summary=row["response_summary"],
            tools_used=row["tools_used"] or [],
            output_schema=row["output_schema"],
            markdown=row.get("markdown"),
            source_urls=row.get("source_urls") or [],
            thinking_steps=thinking_steps,
            thinking_start_ms=row.get("thinking_start_ms"),
            reasoning_text=row.get("reasoning_text"),
            interaction_kind=row.get("interaction_kind"),
            interaction_metadata=interaction_metadata,
            approvals=approvals,
            tool_permissions=tool_permissions,
            references=references,
            formulas=formulas,
            parts=parts,
            document=self._document_from_jsonb(row.get("document")),
            facts=self._facts_list_from_jsonb(row.get("facts")),
            verified_claims=self._verified_claims_list_from_jsonb(
                row.get("verified_claims")
            ),
            formula_fact_ids=self._formula_fact_ids_from_jsonb(
                row.get("formula_fact_ids")
            ),
            stream_version=row.get("stream_version"),
            markdown_compat=row.get("markdown_compat"),
            success=row["success"],
            feedback_vote=row.get("feedback_vote"),
            created_at=row["created_at"],
            similarity=similarity,
        )

    async def _generate_embedding(self, text: str) -> str | None:
        """Generate embedding string for a text, or None if no embedder."""
        import asyncio

        if not self._embedder:
            return None
        embedding = (await asyncio.to_thread(self._embedder, [text]))[0]
        return f"[{','.join(str(x) for x in embedding)}]"

    async def store_interaction(self, interaction: Interaction) -> None:
        """
        Store an interaction. Dual-write mode when tiered memory is enabled:
        writes to both rag_memory_short and rag_conversations for backward compat.
        """
        user_id = self._memory_owner_user_id(interaction)
        if self._use_tiered:
            await self.store_interaction_tiered(interaction, user_id=user_id)
        await self._store_to_conversations(interaction, user_id=user_id)

    async def persist_tool_continuation(
        self,
        *,
        snapshot: Mapping[str, Any],
        session_id: str,
        call_id: str,
        user_id: str,
        run_id: str | None = None,
    ) -> None:
        """Persist a backend-private resumable tool/question checkpoint."""

        payload = json.dumps(dict(snapshot), ensure_ascii=False)
        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_tool_continuations (
                    user_id, session_id, call_id, run_id, status, snapshot,
                    version, decision_id, resolved_at, lease_id,
                    lease_expires_at, created_at, updated_at
                )
                VALUES ($1, $2, $3, $4, 'pending', $5::jsonb,
                        1, NULL, NULL, NULL, NULL, NOW(), NOW())
                ON CONFLICT (user_id, session_id, call_id) DO UPDATE SET
                    run_id = EXCLUDED.run_id,
                    status = 'pending',
                    snapshot = EXCLUDED.snapshot,
                    version = rag_tool_continuations.version + 1,
                    decision_id = NULL,
                    resolved_at = NULL,
                    lease_id = NULL,
                    lease_expires_at = NULL,
                    updated_at = NOW()
                WHERE rag_tool_continuations.status = 'pending'
                """,
                user_id,
                session_id,
                call_id,
                run_id,
                payload,
            )

    async def claim_tool_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        user_id: str,
        lease_id: str,
        lease_seconds: int = 300,
    ) -> dict[str, Any] | None:
        """CAS-claim a pending checkpoint so duplicate resumes cannot execute."""

        async with self._connection() as conn:
            row = await conn.fetchrow(
                """
                UPDATE rag_tool_continuations
                SET status = 'claimed',
                    lease_id = $4::uuid,
                    lease_expires_at = NOW() + make_interval(secs => $5),
                    version = version + 1,
                    updated_at = NOW()
                WHERE user_id = $1
                  AND session_id = $2
                  AND call_id = $3
                  AND (
                      status = 'resolved'
                      OR (
                          status = 'claimed'
                          AND (
                              lease_id = $4::uuid
                              OR lease_expires_at IS NULL
                              OR lease_expires_at <= NOW()
                          )
                      )
                  )
                RETURNING snapshot
                """,
                user_id,
                session_id,
                call_id,
                lease_id,
                max(30, int(lease_seconds)),
            )
        if row is None:
            return None
        parsed = self._parse_jsonb(row.get("snapshot"))
        return dict(parsed) if isinstance(parsed, Mapping) else None

    async def load_tool_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        user_id: str,
    ) -> dict[str, Any] | None:
        """Read a pending checkpoint for permission validation without claiming it."""

        async with self._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT snapshot
                FROM rag_tool_continuations
                WHERE user_id = $1
                  AND session_id = $2
                  AND call_id = $3
                  AND status IN ('pending', 'resolved', 'claimed')
                """,
                user_id,
                session_id,
                call_id,
            )
        if row is None:
            return None
        parsed = self._parse_jsonb(row.get("snapshot"))
        return dict(parsed) if isinstance(parsed, Mapping) else None

    async def list_tool_continuation_states(
        self,
        *,
        session_id: str,
        user_id: str,
    ) -> list[dict[str, Any]]:
        """List non-terminal private continuations for one session.

        ``recoverable`` is computed by PostgreSQL at read time so lease expiry
        uses the database clock shared by all workers.  Callers use every row
        to protect an in-flight run from cold-start abortion, but may only
        execute rows explicitly marked recoverable (resolved or an expired
        claim).
        """

        async with self._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    call_id,
                    run_id,
                    status,
                    CASE
                        WHEN status = 'claimed'
                         AND lease_expires_at > NOW()
                        THEN GREATEST(
                            EXTRACT(EPOCH FROM lease_expires_at - NOW()),
                            0
                        )
                        ELSE NULL
                    END AS retry_after_seconds,
                    CASE
                        WHEN status = 'resolved' THEN TRUE
                        WHEN status = 'claimed'
                         AND (
                            lease_expires_at IS NULL
                            OR lease_expires_at <= NOW()
                         ) THEN TRUE
                        ELSE FALSE
                    END AS recoverable
                FROM rag_tool_continuations
                WHERE user_id = $1
                  AND session_id = $2
                  AND status IN ('pending', 'resolved', 'claimed')
                ORDER BY created_at ASC, call_id ASC
                """,
                user_id,
                session_id,
            )
        return [
            {
                "call_id": str(row["call_id"]),
                "run_id": (
                    str(row["run_id"]) if row.get("run_id") is not None else None
                ),
                "status": str(row["status"]),
                "recoverable": bool(row["recoverable"]),
                "retry_after_seconds": (
                    float(row["retry_after_seconds"])
                    if row.get("retry_after_seconds") is not None
                    else None
                ),
            }
            for row in rows
        ]

    async def resolve_tool_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        user_id: str,
        approved: bool,
        answers: Mapping[str, str] | None = None,
    ) -> bool:
        """Record one immutable user decision before any execution can start.

        The first writer is authoritative. Repeating the same canonical payload
        is idempotent, while a later contradictory click raises a typed conflict
        instead of rewriting history after a warm waiter may already be running.
        """

        normalized_answers = (
            {str(key): str(value) for key, value in sorted(answers.items())}
            if answers
            else None
        )
        resolution_payload = {
            "approved": bool(approved),
            "answers": normalized_answers,
        }
        resolution = json.dumps(
            resolution_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        decision_id = str(uuid.uuid4())
        async with self._connection() as conn, conn.transaction():
            written = await conn.fetchrow(
                """
                UPDATE rag_tool_continuations
                SET status = 'resolved',
                    snapshot = jsonb_set(
                        snapshot,
                        '{resolution}',
                        $4::jsonb,
                        true
                    ),
                    decision_id = $5::uuid,
                    resolved_at = NOW(),
                    version = version + 1,
                    updated_at = NOW()
                WHERE user_id = $1
                  AND session_id = $2
                  AND call_id = $3
                  AND status = 'pending'
                RETURNING snapshot, status, decision_id
                """,
                user_id,
                session_id,
                call_id,
                resolution,
                decision_id,
            )
            if written is not None:
                return True

            # This second statement intentionally runs after the CAS UPDATE.
            # Under READ COMMITTED it sees a concurrent winner once its row
            # lock is released, allowing deterministic idempotency/conflict
            # handling instead of reporting a spurious not-found result.
            existing = await conn.fetchrow(
                """
                SELECT status, snapshot, decision_id
                FROM rag_tool_continuations
                WHERE user_id = $1
                  AND session_id = $2
                  AND call_id = $3
                """,
                user_id,
                session_id,
                call_id,
            )

        if existing is None:
            return False
        status = existing.get("status")
        if status not in {"resolved", "claimed"}:
            return False
        snapshot = self._parse_jsonb(existing.get("snapshot"))
        stored_resolution = (
            snapshot.get("resolution") if isinstance(snapshot, Mapping) else None
        )
        if stored_resolution == resolution_payload:
            return True
        raise ToolContinuationResolutionConflict(
            session_id=session_id,
            call_id=call_id,
        )

    async def complete_tool_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        user_id: str,
        lease_id: str | None = None,
    ) -> bool:
        """Mark a checkpoint consumed and erase its private payload."""

        async with self._connection() as conn:
            result = await conn.execute(
                """
                UPDATE rag_tool_continuations
                SET status = 'completed',
                    snapshot = '{}'::jsonb,
                    lease_id = NULL,
                    lease_expires_at = NULL,
                    version = version + 1,
                    updated_at = NOW()
                WHERE user_id = $1
                  AND session_id = $2
                  AND call_id = $3
                  AND status <> 'completed'
                  AND ($4::uuid IS NULL OR lease_id = $4::uuid)
                """,
                user_id,
                session_id,
                call_id,
                lease_id,
            )
        return result.endswith(" 1")

    async def release_tool_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        user_id: str,
        lease_id: str,
    ) -> bool:
        """Release a failed detached continuation for an explicit retry."""

        async with self._connection() as conn:
            result = await conn.execute(
                """
                UPDATE rag_tool_continuations
                SET status = 'resolved',
                    lease_id = NULL,
                    lease_expires_at = NULL,
                    version = version + 1,
                    updated_at = NOW()
                WHERE user_id = $1
                  AND session_id = $2
                  AND call_id = $3
                  AND status = 'claimed'
                  AND lease_id = $4::uuid
                """,
                user_id,
                session_id,
                call_id,
                lease_id,
            )
        return result.endswith(" 1")

    def _memory_owner_user_id(self, interaction: Interaction) -> str:
        return get_ledger_owner_user_id() or self._interaction_user_id(interaction)

    def _interaction_user_id(self, interaction: Interaction) -> str:
        metadata = interaction.interaction_metadata
        if isinstance(metadata, dict):
            value = metadata.get("user_id") or metadata.get("actor")
            if isinstance(value, str) and value.strip():
                return value.strip()
        return self._default_user_id

    async def set_interaction_feedback(
        self,
        *,
        session_id: str,
        interaction_id: str,
        actor: str,
        vote: int | None,
        user_id: str | None = None,
    ) -> Interaction:
        """Persist the current thumbs feedback for one assistant interaction."""
        if vote not in {-1, 1, None}:
            raise ValueError("feedback vote must be 1, -1, or None")

        owner = user_id or actor or self._default_user_id
        async with self._connection() as conn:
            async with conn.transaction():
                exists = await conn.fetchval(
                    """
                    SELECT 1
                    FROM rag_conversations
                    WHERE id = $1 AND session_id = $2 AND user_id = $3
                    """,
                    interaction_id,
                    session_id,
                    owner,
                )
                if exists is None:
                    raise KeyError(interaction_id)

                if vote is None:
                    await conn.execute(
                        """
                        DELETE FROM rag_interaction_feedback
                        WHERE interaction_id = $1 AND session_id = $2
                          AND user_id = $3
                        """,
                        interaction_id,
                        session_id,
                        owner,
                    )
                else:
                    await conn.execute(
                        """
                        INSERT INTO rag_interaction_feedback
                            (interaction_id, user_id, session_id, actor, vote, updated_at)
                        VALUES ($1, $2, $3, $4, $5, NOW())
                        ON CONFLICT (interaction_id) DO UPDATE SET
                            user_id = EXCLUDED.user_id,
                            session_id = EXCLUDED.session_id,
                            actor = EXCLUDED.actor,
                            vote = EXCLUDED.vote,
                            updated_at = NOW()
                        """,
                        interaction_id,
                        owner,
                        session_id,
                        actor,
                        vote,
                    )

                row = await conn.fetchrow(
                    """
                    SELECT c.*, f.vote AS feedback_vote
                    FROM rag_conversations AS c
                    LEFT JOIN rag_interaction_feedback AS f
                        ON f.interaction_id = c.id
                    WHERE c.id = $1 AND c.session_id = $2
                      AND c.user_id = $3
                    """,
                    interaction_id,
                    session_id,
                    owner,
                )
                if row is None:
                    raise KeyError(interaction_id)
                return self._interaction_from_rag_conversation_row(row)

    async def _store_to_conversations(
        self,
        interaction: Interaction,
        *,
        user_id: str | None = None,
    ) -> None:
        """Legacy write path: store to rag_conversations."""
        import json as json_lib

        emb_str = await self._generate_embedding(interaction.query)

        thinking_steps_json = (
            json_lib.dumps(interaction.thinking_steps)
            if interaction.thinking_steps
            else None
        )
        references_json = (
            json_lib.dumps(interaction.references)
            if interaction.references
            else None
        )
        formulas_json = (
            json_lib.dumps(interaction.formulas)
            if interaction.formulas
            else None
        )
        canonical_parts = self._canonical_parts(
            parts=interaction.parts,
            document=interaction.document,
            markdown_compat=interaction.markdown_compat,
            markdown=interaction.markdown,
        )
        parts_json = json_lib.dumps(canonical_parts)
        facts_json = (
            json_lib.dumps(interaction.facts)
            if interaction.facts
            else None
        )
        verified_claims_json = (
            json_lib.dumps(interaction.verified_claims)
            if interaction.verified_claims
            else None
        )
        formula_fact_ids_json = (
            json_lib.dumps(interaction.formula_fact_ids)
            if interaction.formula_fact_ids
            else None
        )
        approvals_json = (
            json_lib.dumps(interaction.approvals)
            if interaction.approvals
            else None
        )
        interaction_metadata_json = (
            json_lib.dumps(interaction.interaction_metadata)
            if interaction.interaction_metadata
            else None
        )
        tool_permissions_json = (
            json_lib.dumps(interaction.tool_permissions)
            if interaction.tool_permissions
            else None
        )

        owner = user_id or self._interaction_user_id(interaction)
        async with self._connection() as conn:
            async with conn.transaction():
                meta = await conn.fetchrow(
                    """
                    SELECT active_branch_id, active_tip_interaction_id
                    FROM rag_session_meta
                    WHERE session_id = $1 AND user_id = $2
                    """,
                    interaction.session_id,
                    owner,
                )
                active_branch_id = meta["active_branch_id"] if meta else None
                active_tip_interaction_id = meta["active_tip_interaction_id"] if meta else None
                if active_tip_interaction_id is None:
                    active_tip_interaction_id = await self._ensure_legacy_branch_links(
                        conn,
                        session_id=interaction.session_id,
                    )
                    active_branch_id = await conn.fetchval(
                        """
                        SELECT branch_id
                        FROM rag_conversations
                        WHERE session_id = $1 AND id = $2
                        """,
                        interaction.session_id,
                        active_tip_interaction_id,
                    )
                has_explicit_branch = interaction.branch_id is not None
                branch_id = interaction.branch_id or active_branch_id or f"branch-{uuid.uuid4()}"
                parent_interaction_id = (
                    interaction.parent_interaction_id
                    if interaction.parent_interaction_id is not None or has_explicit_branch
                    else active_tip_interaction_id
                )
                if parent_interaction_id == interaction.interaction_id:
                    parent_interaction_id = await conn.fetchval(
                        """
                        SELECT parent_interaction_id
                        FROM rag_conversations
                        WHERE session_id = $1 AND id = $2
                        """,
                        interaction.session_id,
                        interaction.interaction_id,
                    )
                interaction = interaction.model_copy(
                    update={
                        "parent_interaction_id": parent_interaction_id,
                        "branch_id": branch_id,
                    }
                )
                await conn.execute(
                    """
                    INSERT INTO rag_conversations
                    (id, session_id, parent_interaction_id, branch_id, branch_origin_id,
                     user_id, query, response_summary, tools_used, output_schema,
                     markdown, source_urls, thinking_steps, thinking_start_ms,
                     reasoning_text, interaction_kind, interaction_metadata,
                     approvals, tool_permissions, "references", formulas, parts, document, facts,
                     verified_claims, formula_fact_ids, stream_version, markdown_compat, embedding,
                     success, created_at)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13::jsonb,
                            $14, $15, $16, $17::jsonb, $18::jsonb, $19::jsonb, $20::jsonb,
                            $21::jsonb, $22::jsonb, NULL, $23::jsonb, $24::jsonb, $25::jsonb,
                            $26, $27, $28::vector, $29, $30)
                    ON CONFLICT (id) DO UPDATE SET
                        user_id = EXCLUDED.user_id,
                        parent_interaction_id = EXCLUDED.parent_interaction_id,
                        branch_id = EXCLUDED.branch_id,
                        branch_origin_id = EXCLUDED.branch_origin_id,
                        response_summary = EXCLUDED.response_summary,
                        tools_used = EXCLUDED.tools_used,
                        output_schema = EXCLUDED.output_schema,
                        markdown = EXCLUDED.markdown,
                        source_urls = EXCLUDED.source_urls,
                        thinking_steps = EXCLUDED.thinking_steps,
                        thinking_start_ms = EXCLUDED.thinking_start_ms,
                        reasoning_text = EXCLUDED.reasoning_text,
                        interaction_kind = EXCLUDED.interaction_kind,
                        interaction_metadata = EXCLUDED.interaction_metadata,
                        approvals = EXCLUDED.approvals,
                        tool_permissions = EXCLUDED.tool_permissions,
                        "references" = EXCLUDED."references",
                        formulas = EXCLUDED.formulas,
                        parts = EXCLUDED.parts,
                        document = EXCLUDED.document,
                        facts = EXCLUDED.facts,
                        verified_claims = EXCLUDED.verified_claims,
                        formula_fact_ids = EXCLUDED.formula_fact_ids,
                        stream_version = EXCLUDED.stream_version,
                        markdown_compat = EXCLUDED.markdown_compat,
                        success = EXCLUDED.success
                    """,
                    interaction.interaction_id,
                    interaction.session_id,
                    interaction.parent_interaction_id,
                    interaction.branch_id,
                    interaction.branch_origin_id,
                    owner,
                    interaction.query,
                    interaction.response_summary,
                    interaction.tools_used,
                    interaction.output_schema,
                    interaction.markdown,
                    interaction.source_urls,
                    thinking_steps_json,
                    interaction.thinking_start_ms,
                    interaction.reasoning_text,
                    interaction.interaction_kind,
                    interaction_metadata_json,
                    approvals_json,
                    tool_permissions_json,
                    references_json,
                    formulas_json,
                    parts_json,
                    facts_json,
                    verified_claims_json,
                    formula_fact_ids_json,
                    interaction.stream_version,
                    None,
                    emb_str,
                    interaction.success,
                    interaction.created_at,
                )
                await conn.execute(
                    """
                    INSERT INTO rag_session_meta (
                        session_id, user_id, title, active_branch_id,
                        active_tip_interaction_id, updated_at
                    )
                    VALUES ($1, $2, '', $3, $4, NOW())
                    ON CONFLICT (session_id) DO UPDATE SET
                        user_id = EXCLUDED.user_id,
                        active_branch_id = EXCLUDED.active_branch_id,
                        active_tip_interaction_id = EXCLUDED.active_tip_interaction_id,
                        updated_at = NOW()
                    WHERE rag_session_meta.user_id = EXCLUDED.user_id
                    """,
                    interaction.session_id,
                    owner,
                    interaction.branch_id,
                    interaction.interaction_id,
                )

        logger.info(
            "interaction_stored",
            interaction_id=interaction.interaction_id,
            session_id=interaction.session_id,
            tools_used=interaction.tools_used,
            markdown_len=len(interaction.markdown or ""),
        )

    # ------------------------------------------------------------------
    # Tiered Write Methods
    # ------------------------------------------------------------------

    async def store_interaction_tiered(
        self,
        interaction: Interaction,
        *,
        user_id: str | None = None,
    ) -> None:
        """Write an interaction to rag_memory_short with importance_weight and TTL."""
        import json as json_lib

        emb_str = await self._generate_embedding(interaction.query)
        owner = user_id or self._memory_owner_user_id(interaction)

        thinking_steps_json = (
            json_lib.dumps(interaction.thinking_steps)
            if interaction.thinking_steps
            else None
        )
        references_json = (
            json_lib.dumps(interaction.references)
            if interaction.references
            else None
        )
        formulas_json = (
            json_lib.dumps(interaction.formulas)
            if interaction.formulas
            else None
        )
        canonical_parts = self._canonical_parts(
            parts=interaction.parts,
            document=interaction.document,
            markdown_compat=interaction.markdown_compat,
            markdown=interaction.markdown,
        )
        parts_json = json_lib.dumps(canonical_parts)
        facts_json = (
            json_lib.dumps(interaction.facts)
            if interaction.facts
            else None
        )
        verified_claims_json = (
            json_lib.dumps(interaction.verified_claims)
            if interaction.verified_claims
            else None
        )
        formula_fact_ids_json = (
            json_lib.dumps(interaction.formula_fact_ids)
            if interaction.formula_fact_ids
            else None
        )
        approvals_json = (
            json_lib.dumps(interaction.approvals)
            if interaction.approvals
            else None
        )
        interaction_metadata_json = (
            json_lib.dumps(interaction.interaction_metadata)
            if interaction.interaction_metadata
            else None
        )
        tool_permissions_json = (
            json_lib.dumps(interaction.tool_permissions)
            if interaction.tool_permissions
            else None
        )

        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_session_meta (session_id, user_id, title, updated_at)
                VALUES ($1, $2, '', NOW())
                ON CONFLICT (session_id) DO NOTHING
                """,
                interaction.session_id,
                owner,
            )
            await conn.execute(
                """
                INSERT INTO rag_memory_short
                (id, session_id, query, response_summary, tools_used, output_schema,
                 markdown, source_urls, thinking_steps, thinking_start_ms,
                 reasoning_text, interaction_kind, interaction_metadata,
                 approvals, tool_permissions, "references", formulas, parts, document, facts,
                 verified_claims, formula_fact_ids, stream_version, markdown_compat, embedding,
                 success, importance_weight, created_at, expires_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11,
                        $12, $13::jsonb, $14::jsonb, $15::jsonb, $16::jsonb, $17::jsonb,
                        $18::jsonb, NULL, $19::jsonb, $20::jsonb, $21::jsonb, $22, $23,
                        $24::vector, $25, $26, $27::timestamptz,
                        $27::timestamptz + INTERVAL '7 days')
                ON CONFLICT (id) DO UPDATE SET
                    response_summary = EXCLUDED.response_summary,
                    tools_used = EXCLUDED.tools_used,
                    output_schema = EXCLUDED.output_schema,
                    markdown = EXCLUDED.markdown,
                    source_urls = EXCLUDED.source_urls,
                    thinking_steps = EXCLUDED.thinking_steps,
                    thinking_start_ms = EXCLUDED.thinking_start_ms,
                    reasoning_text = EXCLUDED.reasoning_text,
                    interaction_kind = EXCLUDED.interaction_kind,
                    interaction_metadata = EXCLUDED.interaction_metadata,
                    approvals = EXCLUDED.approvals,
                    tool_permissions = EXCLUDED.tool_permissions,
                    "references" = EXCLUDED."references",
                    formulas = EXCLUDED.formulas,
                    parts = EXCLUDED.parts,
                    document = EXCLUDED.document,
                    facts = EXCLUDED.facts,
                    verified_claims = EXCLUDED.verified_claims,
                    formula_fact_ids = EXCLUDED.formula_fact_ids,
                    stream_version = EXCLUDED.stream_version,
                    markdown_compat = EXCLUDED.markdown_compat,
                    success = EXCLUDED.success
                """,
                interaction.interaction_id,
                interaction.session_id,
                interaction.query,
                interaction.response_summary,
                interaction.tools_used,
                interaction.output_schema,
                interaction.markdown,
                interaction.source_urls,
                thinking_steps_json,
                interaction.thinking_start_ms,
                interaction.reasoning_text,
                interaction.interaction_kind,
                interaction_metadata_json,
                approvals_json,
                tool_permissions_json,
                references_json,
                formulas_json,
                parts_json,
                facts_json,
                verified_claims_json,
                formula_fact_ids_json,
                interaction.stream_version,
                None,
                emb_str,
                interaction.success,
                1.0,
                interaction.created_at,
            )

        logger.debug(
            "interaction_stored_short",
            interaction_id=interaction.interaction_id,
            session_id=interaction.session_id,
        )

    async def store_digest(self, digest: SessionDigest) -> None:
        """Write a session digest to rag_memory_long."""
        import json as json_lib

        embed_text = f"{digest.summary} {' '.join(digest.key_insights)}"
        emb_str = await self._generate_embedding(embed_text)
        tool_runtime_state_json = (
            json_lib.dumps(digest.tool_runtime_state)
            if digest.tool_runtime_state
            else None
        )

        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_memory_long
                (id, session_id, summary, key_insights, tools_used,
                 entities_extracted, emotional_tone, interaction_count,
                 query_themes, tool_runtime_state, embedding, importance_weight, created_at,
                 session_start, session_end)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb,
                        $11::vector, $12, $13, $14, $15)
                ON CONFLICT (id) DO UPDATE SET
                    summary = EXCLUDED.summary,
                    key_insights = EXCLUDED.key_insights,
                    importance_weight = EXCLUDED.importance_weight,
                    tool_runtime_state = EXCLUDED.tool_runtime_state
                """,
                digest.id,
                digest.session_id,
                digest.summary,
                digest.key_insights,
                digest.tools_used,
                digest.entities_extracted,
                digest.emotional_tone,
                digest.interaction_count,
                digest.query_themes,
                tool_runtime_state_json,
                emb_str,
                digest.importance_weight,
                digest.created_at,
                digest.session_start,
                digest.session_end,
            )

        logger.info(
            "digest_stored",
            digest_id=digest.id,
            session_id=digest.session_id,
            interaction_count=digest.interaction_count,
        )

    async def upsert_entity(self, entity: MemoryEntity) -> None:
        """
        Upsert an entity to rag_memory_entity.

        Logic:
        - If same name+type exists with different value: supersede old, insert new
        - Same name+type, same value: bump last_seen_at + corroboration_count
        - If not exists: insert new
        """
        import json as json_lib

        emb_str = await self._generate_embedding(
            f"{entity.entity_name} {entity.entity_type} {entity.entity_value or ''}"
        )
        metadata_json = json_lib.dumps(entity.metadata) if entity.metadata else "{}"

        async with self._connection() as conn:
            # Find existing active entity with same name+type
            existing = await conn.fetchrow(
                """
                SELECT id, entity_value, entity_value_numeric, corroboration_count
                FROM rag_memory_entity
                WHERE entity_name = $1 AND entity_type = $2 AND superseded_by IS NULL
                ORDER BY last_seen_at DESC
                LIMIT 1
                """,
                entity.entity_name,
                entity.entity_type,
            )

            if existing:
                old_value = existing["entity_value"]
                if old_value == entity.entity_value:
                    # Same value — corroborate
                    await conn.execute(
                        """
                        UPDATE rag_memory_entity
                        SET last_seen_at = NOW(),
                            corroboration_count = corroboration_count + 1
                        WHERE id = $1
                        """,
                        existing["id"],
                    )
                    logger.debug(
                        "entity_corroborated",
                        entity_name=entity.entity_name,
                        count=existing["corroboration_count"] + 1,
                    )
                    return
                else:
                    # Value changed — supersede old, insert new with inherited count
                    await conn.execute(
                        """
                        UPDATE rag_memory_entity
                        SET superseded_by = $1
                        WHERE id = $2
                        """,
                        entity.id,
                        existing["id"],
                    )
                    entity.corroboration_count = existing["corroboration_count"] + 1

            # Insert new entity
            await conn.execute(
                """
                INSERT INTO rag_memory_entity
                (id, entity_name, entity_type, entity_value, entity_value_numeric,
                 source_type, source_session_id, source_interaction_id,
                 confidence, corroboration_count, tags, metadata, embedding,
                 first_seen_at, last_seen_at, superseded_by)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11,
                        $12::jsonb, $13::vector, $14, $15, $16)
                ON CONFLICT (id) DO NOTHING
                """,
                entity.id,
                entity.entity_name,
                entity.entity_type,
                entity.entity_value,
                entity.entity_value_numeric,
                entity.source_type,
                entity.source_session_id,
                entity.source_interaction_id,
                entity.confidence,
                entity.corroboration_count,
                entity.tags,
                metadata_json,
                emb_str,
                entity.first_seen_at,
                entity.last_seen_at,
                entity.superseded_by,
            )

        logger.debug(
            "entity_upserted",
            entity_name=entity.entity_name,
            entity_type=entity.entity_type,
            source_type=entity.source_type,
        )

    async def cleanup_expired_short(self) -> int:
        """Delete expired short-term interactions. Returns count deleted."""
        async with self._connection() as conn:
            result = await conn.execute(
                "DELETE FROM rag_memory_short WHERE expires_at < NOW()"
            )
        deleted = int(result.split()[-1])
        if deleted:
            logger.info("short_memory_cleaned", deleted=deleted)
        return deleted

    async def mark_short_as_digested(self, session_id: str) -> int:
        """Mark short-term interactions as ready for cleanup after digest."""
        async with self._connection() as conn:
            result = await conn.execute(
                """
                UPDATE rag_memory_short
                SET expires_at = NOW()
                WHERE session_id = $1 AND expires_at > NOW()
                """,
                session_id,
            )
        updated = int(result.split()[-1])
        logger.debug("short_marked_digested", session_id=session_id, count=updated)
        return updated

    async def retrieve_session_history(
        self,
        session_id: str,
        limit: int = 10,
        *,
        user_id: str | None = None,
    ) -> list[Interaction]:
        """
        Get recent interactions from the current session (exact match).

        Args:
            session_id: The session identifier
            limit: Maximum number of interactions to retrieve

        Returns:
            List of Interactions ordered by most recent first
        """
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            rows = await conn.fetch(
                """
                SELECT c.*, f.vote AS feedback_vote
                FROM rag_conversations AS c
                LEFT JOIN rag_interaction_feedback AS f
                    ON f.interaction_id = c.id
                WHERE c.session_id = $1 AND c.user_id = $3
                ORDER BY c.created_at DESC
                LIMIT $2
                """,
                session_id,
                limit,
                owner,
            )

            interactions = []
            for row in rows:
                interaction = self._interaction_from_rag_conversation_row(row)
                await self._maybe_backfill_parts(
                    conn,
                    table_name="rag_conversations",
                    interaction_id=interaction.interaction_id,
                    existing_parts=row.get("parts"),
                    canonical_parts=interaction.parts or [],
                )
                interactions.append(interaction)

        logger.debug(
            "session_history_retrieved",
            session_id=session_id,
            count=len(interactions),
        )

        return interactions

    async def get_active_session_history(
        self,
        session_id: str,
        limit: int = 10,
        *,
        user_id: str | None = None,
    ) -> list[Interaction]:
        """Return interactions on the active branch chain, newest first."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            meta = await conn.fetchrow(
                """
                SELECT active_branch_id, active_tip_interaction_id
                FROM rag_session_meta
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            active_branch_id = meta["active_branch_id"] if meta else None
            active_tip = meta["active_tip_interaction_id"] if meta else None
            if not active_tip:
                return await self.retrieve_session_history(
                    session_id=session_id,
                    limit=limit,
                    user_id=owner,
                )

            rows = await conn.fetch(
                """
                WITH RECURSIVE active_chain AS (
                    SELECT c.*, 0 AS depth, ARRAY[c.id] AS path
                    FROM rag_conversations AS c
                    WHERE c.session_id = $1 AND c.id = $2 AND c.user_id = $4
                    UNION ALL
                    SELECT parent.*, active_chain.depth + 1 AS depth, active_chain.path || parent.id
                    FROM rag_conversations AS parent
                    JOIN active_chain
                        ON parent.id = active_chain.parent_interaction_id
                       AND parent.session_id = $1
                       AND parent.user_id = $4
                    WHERE NOT parent.id = ANY(active_chain.path)
                )
                SELECT c.*, f.vote AS feedback_vote
                FROM active_chain AS c
                LEFT JOIN rag_interaction_feedback AS f
                    ON f.interaction_id = c.id
                ORDER BY c.depth ASC
                LIMIT $3
                """,
                session_id,
                active_tip,
                limit,
                owner,
            )

            # Historical bug guard: a retry/upsert could set an interaction's
            # parent to itself, truncating the recursive active-chain read.
            # Rows on the active branch are still the visible transcript, so
            # merge them back in read-time while preserving recursive ancestry
            # from pre-branch parents.
            if active_branch_id:
                branch_rows = await conn.fetch(
                    """
                    SELECT c.*, f.vote AS feedback_vote
                    FROM rag_conversations AS c
                    LEFT JOIN rag_interaction_feedback AS f
                        ON f.interaction_id = c.id
                    WHERE c.session_id = $1
                      AND c.branch_id = $2
                      AND c.user_id = $4
                      AND c.created_at <= (
                        SELECT created_at
                        FROM rag_conversations
                        WHERE session_id = $1 AND id = $3
                      )
                    ORDER BY c.created_at DESC, c.id DESC
                    LIMIT $5
                    """,
                    session_id,
                    active_branch_id,
                    active_tip,
                    owner,
                    limit,
                )
                seen_ids = {row["id"] for row in branch_rows}
                rows = [
                    *branch_rows,
                    *(row for row in rows if row["id"] not in seen_ids),
                ][:limit]

            if not rows:
                return await self.retrieve_session_history(
                    session_id=session_id,
                    limit=limit,
                    user_id=owner,
                )

            interactions = []
            for row in rows:
                interaction = self._interaction_from_rag_conversation_row(row)
                await self._maybe_backfill_parts(
                    conn,
                    table_name="rag_conversations",
                    interaction_id=interaction.interaction_id,
                    existing_parts=row.get("parts"),
                    canonical_parts=interaction.parts or [],
                )
                interactions.append(interaction)

        logger.debug(
            "active_session_history_retrieved",
            session_id=session_id,
            count=len(interactions),
        )
        return interactions

    async def get_active_chain_interaction_ids(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> set[str] | None:
        """Return interaction ids on the active branch chain (VES-168 filter).

        Reuses the same recursive active-chain + branch-merge logic as
        :meth:`get_active_session_history` but selects only ids and applies no
        limit — the WS replay path needs the full active chain so it can keep
        only those runs (``run_id == interaction_id`` on the main path).

        Returns ``None`` when there is no ``active_tip_interaction_id`` (the
        caller must then replay unfiltered, matching the
        ``retrieve_session_history`` fallback). An empty set means an active
        tip exists but resolves to no rows.
        """
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            meta = await conn.fetchrow(
                """
                SELECT active_branch_id, active_tip_interaction_id
                FROM rag_session_meta
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            active_branch_id = meta["active_branch_id"] if meta else None
            active_tip = meta["active_tip_interaction_id"] if meta else None
            if not active_tip:
                return None

            rows = await conn.fetch(
                """
                WITH RECURSIVE active_chain AS (
                    SELECT c.id, c.parent_interaction_id, ARRAY[c.id] AS path
                    FROM rag_conversations AS c
                    WHERE c.session_id = $1 AND c.id = $2 AND c.user_id = $3
                    UNION ALL
                    SELECT parent.id, parent.parent_interaction_id,
                           active_chain.path || parent.id
                    FROM rag_conversations AS parent
                    JOIN active_chain
                        ON parent.id = active_chain.parent_interaction_id
                       AND parent.session_id = $1
                       AND parent.user_id = $3
                    WHERE NOT parent.id = ANY(active_chain.path)
                )
                SELECT id FROM active_chain
                """,
                session_id,
                active_tip,
                owner,
            )
            ids = {str(row["id"]) for row in rows}

            # Mirror the read-time branch-merge guard in
            # ``get_active_session_history``: a self-parenting retry/upsert can
            # truncate the recursive walk, so include all rows on the active
            # branch up to the tip's created_at.
            if active_branch_id:
                branch_rows = await conn.fetch(
                    """
                    SELECT c.id
                    FROM rag_conversations AS c
                    WHERE c.session_id = $1
                      AND c.branch_id = $2
                      AND c.user_id = $3
                      AND c.created_at <= (
                        SELECT created_at
                        FROM rag_conversations
                        WHERE session_id = $1 AND id = $4
                      )
                    """,
                    session_id,
                    active_branch_id,
                    owner,
                    active_tip,
                )
                ids.update(str(row["id"]) for row in branch_rows)
            if not ids:
                rows = await conn.fetch(
                    """
                    SELECT id
                    FROM rag_conversations
                    WHERE session_id = $1
                      AND user_id = $2
                    ORDER BY created_at DESC, id DESC
                    """,
                    session_id,
                    owner,
                )
                return {str(row["id"]) for row in rows}
            return ids

    async def get_interaction(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str | None = None,
    ) -> Interaction:
        """Fetch one interaction in a session for branch validation."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            row = await conn.fetchrow(
                """
                SELECT c.*, f.vote AS feedback_vote
                FROM rag_conversations AS c
                LEFT JOIN rag_interaction_feedback AS f
                    ON f.interaction_id = c.id
                WHERE c.session_id = $1
                  AND c.id = $2
                  AND c.user_id = $3
                """,
                session_id,
                interaction_id,
                owner,
            )
            if row is None:
                raise KeyError(interaction_id)
            interaction = self._interaction_from_rag_conversation_row(row)
            await self._maybe_backfill_parts(
                conn,
                table_name="rag_conversations",
                interaction_id=interaction.interaction_id,
                existing_parts=row.get("parts"),
                canonical_parts=interaction.parts or [],
            )
            return interaction

    async def get_active_tip_interaction_id(
        self, session_id: str, *, user_id: str | None = None
    ) -> str | None:
        """Return the current active tip for optimistic branch validation."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            return await conn.fetchval(
                """
                SELECT active_tip_interaction_id
                FROM rag_session_meta
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )

    async def retrieve_similar(
        self,
        query: str,
        k: int = 3,
        exclude_session_id: str | None = None,
        *,
        user_id: str | None = None,
    ) -> list[Interaction]:
        """
        Semantic search for similar interactions across ALL sessions.

        Args:
            query: The query text to find similar interactions
            k: Maximum number of results to return
            exclude_session_id: Optional session ID to exclude from results
                               (useful to avoid duplicates with session history)

        Returns:
            List of Interactions with similarity scores, ordered by similarity
        """
        import asyncio

        if not self._embedder:
            logger.debug("similarity_search_skipped", reason="embedder_unavailable")
            return []

        # Generate query embedding in a thread to avoid blocking the event loop
        embedding = (await asyncio.to_thread(self._embedder, [query]))[0]
        emb_str = f"[{','.join(str(x) for x in embedding)}]"

        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            if exclude_session_id:
                rows = await conn.fetch(
                    """
                    SELECT c.*, f.vote AS feedback_vote,
                           GREATEST(
                               0.0,
                               LEAST(
                                   1.0,
                                   (1 - (c.embedding <=> $1::vector))
                                   + CASE f.vote
                                       WHEN 1 THEN 0.08
                                       WHEN -1 THEN -0.20
                                       ELSE 0.0
                                     END
                               )
                           ) AS similarity
                    FROM rag_conversations AS c
                    LEFT JOIN rag_interaction_feedback AS f
                        ON f.interaction_id = c.id
                    WHERE c.session_id != $3
                      AND c.user_id = $4
                      AND COALESCE(c.interaction_kind, 'chat_turn') = 'chat_turn'
                    ORDER BY similarity DESC, c.embedding <=> $1::vector
                    LIMIT $2
                    """,
                    emb_str,
                    k,
                    exclude_session_id,
                    owner,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT c.*, f.vote AS feedback_vote,
                           GREATEST(
                               0.0,
                               LEAST(
                                   1.0,
                                   (1 - (c.embedding <=> $1::vector))
                                   + CASE f.vote
                                       WHEN 1 THEN 0.08
                                       WHEN -1 THEN -0.20
                                       ELSE 0.0
                                     END
                               )
                           ) AS similarity
                    FROM rag_conversations AS c
                    LEFT JOIN rag_interaction_feedback AS f
                        ON f.interaction_id = c.id
                    WHERE c.user_id = $3
                      AND COALESCE(c.interaction_kind, 'chat_turn') = 'chat_turn'
                    ORDER BY similarity DESC, c.embedding <=> $1::vector
                    LIMIT $2
                    """,
                    emb_str,
                    k,
                    owner,
                )

            interactions = []
            for row in rows:
                interaction = self._interaction_from_rag_conversation_row(
                    row,
                    similarity=float(row["similarity"]),
                )
                await self._maybe_backfill_parts(
                    conn,
                    table_name="rag_conversations",
                    interaction_id=interaction.interaction_id,
                    existing_parts=row.get("parts"),
                    canonical_parts=interaction.parts or [],
                )
                interactions.append(interaction)

        logger.debug(
            "similar_interactions_retrieved",
            query_preview=query[:50],
            count=len(interactions),
        )

        return interactions

    async def retrieve_context(
        self,
        session_id: str,
        query: str,
        session_limit: int = 5,
        similar_limit: int = 3,
        similarity_threshold: float = 0.5,
        *,
        user_id: str | None = None,
    ) -> MemoryContext:
        """
        Combined retrieval: session history + semantic search.

        When tiered memory is enabled, dispatches to retrieve_context_tiered()
        which adds session digests, known entities, and (when ``self._curated``
        is wired) agent-curated memories.

        ``user_id`` is forwarded to the curated layer; defaults to the
        service's ``default_user_id`` for single-tenant deployments. Existing
        callers do not need to change.
        """
        if self._use_tiered:
            return await self.retrieve_context_tiered(
                session_id=session_id,
                query=query,
                session_limit=session_limit,
                similar_limit=similar_limit,
                similarity_threshold=similarity_threshold,
                user_id=user_id,
            )
        return await self._retrieve_context_legacy(
            session_id=session_id,
            query=query,
            session_limit=session_limit,
            similar_limit=similar_limit,
            similarity_threshold=similarity_threshold,
            user_id=user_id,
        )

    async def _retrieve_context_legacy(
        self,
        session_id: str,
        query: str,
        session_limit: int = 5,
        similar_limit: int = 3,
        similarity_threshold: float = 0.5,
        *,
        user_id: str | None = None,
    ) -> MemoryContext:
        """Retrieve current-session context from the active branch chain."""
        session_history = await self.get_active_session_history(
            session_id,
            limit=session_limit,
            user_id=user_id,
        )
        session_history = _filter_session_context_interactions(session_history)

        similar_across_sessions = await self.retrieve_similar(
            query,
            k=similar_limit,
            exclude_session_id=session_id,
            user_id=user_id,
        )

        similar_filtered = [
            i for i in similar_across_sessions
            if i.similarity is not None and i.similarity >= similarity_threshold
        ]

        context = MemoryContext(
            session_interactions=session_history,
            similar_interactions=similar_filtered,
        )

        logger.info(
            "memory_context_retrieved",
            session_id=session_id,
            session_count=len(session_history),
            similar_count=len(similar_filtered),
            is_empty=context.is_empty,
        )

        return context

    # ------------------------------------------------------------------
    # Tiered Retrieval Methods
    # ------------------------------------------------------------------

    async def retrieve_session_from_short(
        self,
        session_id: str,
        limit: int = 10,
        *,
        include_non_chat_turns: bool = False,
    ) -> list[Interaction]:
        """Retrieve current session interactions from rag_memory_short."""
        interaction_kind_filter = (
            ""
            if include_non_chat_turns
            else "AND COALESCE(interaction_kind, 'chat_turn') = 'chat_turn'"
        )
        async with self._connection() as conn:
            rows = await conn.fetch(
                f"""
                SELECT id, session_id, query, response_summary, tools_used,
                       output_schema, markdown, source_urls, thinking_steps,
                       thinking_start_ms, reasoning_text, interaction_kind, interaction_metadata,
                       approvals, tool_permissions,
                       "references", formulas,
                       parts, document, facts, verified_claims, formula_fact_ids,
                       stream_version, markdown_compat, success, created_at
                FROM rag_memory_short
                WHERE session_id = $1
                  AND expires_at > NOW()
                  {interaction_kind_filter}
                ORDER BY created_at DESC
                LIMIT $2
                """,
                session_id,
                limit,
            )

            interactions = []
            for row in rows:
                interaction = Interaction(
                    interaction_id=row["id"],
                    session_id=row["session_id"],
                    query=row["query"],
                    response_summary=row["response_summary"],
                    tools_used=row["tools_used"] or [],
                    output_schema=row["output_schema"],
                    markdown=row.get("markdown"),
                    source_urls=row.get("source_urls") or [],
                    thinking_steps=self._parse_jsonb(row["thinking_steps"]),
                    thinking_start_ms=row.get("thinking_start_ms"),
                    reasoning_text=row.get("reasoning_text"),
                    interaction_kind=row.get("interaction_kind"),
                    interaction_metadata=self._parse_jsonb(
                        row.get("interaction_metadata")
                    ),
                    approvals=self._parse_jsonb(row.get("approvals")),
                    tool_permissions=self._parse_jsonb(row.get("tool_permissions")),
                    references=self._parse_jsonb(row["references"]),
                    formulas=self._parse_jsonb(row["formulas"]),
                    parts=self._canonical_parts(
                        parts=row.get("parts"),
                        document=row.get("document"),
                        markdown_compat=row.get("markdown_compat"),
                        markdown=row.get("markdown"),
                    ),
                    document=self._document_from_jsonb(row.get("document")),
                    facts=self._facts_list_from_jsonb(row.get("facts")),
                    verified_claims=self._verified_claims_list_from_jsonb(
                        row.get("verified_claims")
                    ),
                    formula_fact_ids=self._formula_fact_ids_from_jsonb(
                        row.get("formula_fact_ids")
                    ),
                    stream_version=row.get("stream_version"),
                    markdown_compat=row.get("markdown_compat"),
                    success=row["success"],
                    created_at=row["created_at"],
                )
                await self._maybe_backfill_parts(
                    conn,
                    table_name="rag_memory_short",
                    interaction_id=interaction.interaction_id,
                    existing_parts=row.get("parts"),
                    canonical_parts=interaction.parts or [],
                )
                interactions.append(interaction)
        return interactions

    async def retrieve_digests(
        self,
        query: str,
        k: int = 3,
        exclude_session_id: str | None = None,
        decay_lambda: float = 0.05,
        *,
        user_id: str | None = None,
    ) -> list[SessionDigest]:
        """
        Semantic search on rag_memory_long with time-decay weighting.

        Decay effect (lambda=0.05):
          1 day: 0.95 | 7 days: 0.70 | 30 days: 0.22 | 90 days: 0.01
        """
        if not self._embedder:
            return []

        emb_str = await self._generate_embedding(query)
        if emb_str is None:
            return []

        where_clauses: list[str] = []
        params: list[Any] = [emb_str, k, decay_lambda]
        if exclude_session_id:
            params.append(exclude_session_id)
            where_clauses.append(f"l.session_id != ${len(params)}")
        owner = user_id or self._default_user_id
        params.append(owner)
        where_clauses.append(
            "EXISTS ("
            "SELECT 1 FROM rag_session_meta AS m "
            f"WHERE m.session_id = l.session_id AND m.user_id = ${len(params)}"
            ")"
        )
        where_clause = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        # NOTE on the `EXP((-1.0) * ($3::float8) * ...)` shape: writing the
        # decay factor as `EXP(-$3 * ...)` lets asyncpg send $3 as an
        # untyped parameter, which crashes the planner with
        # `operator is not unique: - unknown` because PG can't pick which
        # unary minus to apply. The explicit `::float8` cast plus the
        # `(-1.0) *` rewrite both pin the type and avoid the unary minus
        # on an unknown-typed parameter.
        async with self._connection() as conn:
            rows = await conn.fetch(
                f"""
                SELECT id, session_id, summary, key_insights, tools_used,
                       entities_extracted, emotional_tone, interaction_count,
                       query_themes, tool_runtime_state, importance_weight, created_at,
                       session_start, session_end,
                       (1 - (embedding <=> $1::vector))
                         * EXP((-1.0) * ($3::float8) * EXTRACT(EPOCH FROM (NOW() - created_at)) / 86400.0)
                         * importance_weight AS weighted_score
                FROM rag_memory_long AS l
                {where_clause}
                ORDER BY weighted_score DESC
                LIMIT $2
                """,
                *params,
            )

        digests = []
        for row in rows:
            digests.append(
                SessionDigest(
                    id=row["id"],
                    session_id=row["session_id"],
                    summary=row["summary"],
                    key_insights=row["key_insights"] or [],
                    tools_used=row["tools_used"] or [],
                    entities_extracted=row["entities_extracted"] or [],
                    emotional_tone=row["emotional_tone"],
                    interaction_count=row["interaction_count"],
                    query_themes=row["query_themes"] or [],
                    tool_runtime_state=self._parse_jsonb(row.get("tool_runtime_state")),
                    importance_weight=row["importance_weight"],
                    created_at=row["created_at"],
                    session_start=row["session_start"],
                    session_end=row["session_end"],
                    weighted_score=(
                        float(row["weighted_score"])
                        if row["weighted_score"]
                        else None
                    ),
                )
            )

        logger.debug("digests_retrieved", count=len(digests), query_preview=query[:50])
        return digests

    async def retrieve_latest_digest_for_session(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> SessionDigest | None:
        if not self._use_tiered:
            return None

        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            row = await conn.fetchrow(
                """
                SELECT id, session_id, summary, key_insights, tools_used,
                       entities_extracted, emotional_tone, interaction_count,
                       query_themes, tool_runtime_state, importance_weight, created_at,
                       session_start, session_end
                FROM rag_memory_long
                WHERE session_id = $1
                  AND EXISTS (
                    SELECT 1
                    FROM rag_session_meta AS m
                    WHERE m.session_id = rag_memory_long.session_id
                      AND m.user_id = $2
                  )
                ORDER BY created_at DESC
                LIMIT 1
                """,
                session_id,
                owner,
            )

        if row is None:
            return None

        return SessionDigest(
            id=row["id"],
            session_id=row["session_id"],
            summary=row["summary"],
            key_insights=row["key_insights"] or [],
            tools_used=row["tools_used"] or [],
            entities_extracted=row["entities_extracted"] or [],
            emotional_tone=row["emotional_tone"],
            interaction_count=row["interaction_count"],
            query_themes=row["query_themes"] or [],
            tool_runtime_state=self._parse_jsonb(row.get("tool_runtime_state")),
            importance_weight=row["importance_weight"],
            created_at=row["created_at"],
            session_start=row["session_start"],
            session_end=row["session_end"],
        )

    async def retrieve_entities(
        self,
        query: str,
        entity_types: list[str] | None = None,
        min_confidence: float = 0.3,
        k: int = 10,
        *,
        user_id: str | None = None,
    ) -> list[MemoryEntity]:
        """
        Retrieve relevant entities via semantic search + filtering.

        Only returns active entities (superseded_by IS NULL).
        """
        if not self._embedder:
            return []

        emb_str = await self._generate_embedding(query)
        if emb_str is None:
            return []

        filters = ["confidence >= $2", "superseded_by IS NULL"]
        params: list[Any] = [emb_str, min_confidence, k]
        if entity_types:
            params.append(entity_types)
            filters.append(f"entity_type = ANY(${len(params)})")
        owner = user_id or self._default_user_id
        params.append(owner)
        owner_param = len(params)
        filters.append(
            "("
            f"EXISTS (SELECT 1 FROM rag_session_meta AS m WHERE m.session_id = source_session_id AND m.user_id = ${owner_param}) "
            f"OR EXISTS (SELECT 1 FROM rag_conversations AS c WHERE c.id = source_interaction_id AND c.user_id = ${owner_param})"
            ")"
        )
        filter_sql = " AND ".join(filters)

        async with self._connection() as conn:
            rows = await conn.fetch(
                f"""
                SELECT id, entity_name, entity_type, entity_value,
                       entity_value_numeric, source_type, source_session_id,
                       source_interaction_id, confidence, corroboration_count,
                       tags, metadata, first_seen_at, last_seen_at, superseded_by,
                       1 - (embedding <=> $1::vector) AS similarity
                FROM rag_memory_entity
                WHERE {filter_sql}
                ORDER BY confidence DESC,
                         (1 - (embedding <=> $1::vector)) DESC,
                         last_seen_at DESC
                LIMIT $3
                """,
                *params,
            )

        entities = []
        for row in rows:
            meta = self._parse_jsonb(row["metadata"]) or {}
            entities.append(
                MemoryEntity(
                    id=row["id"],
                    entity_name=row["entity_name"],
                    entity_type=row["entity_type"],
                    entity_value=row["entity_value"],
                    entity_value_numeric=row["entity_value_numeric"],
                    source_type=row["source_type"],
                    source_session_id=row["source_session_id"],
                    source_interaction_id=row["source_interaction_id"],
                    confidence=row["confidence"],
                    corroboration_count=row["corroboration_count"],
                    tags=row["tags"] or [],
                    metadata=meta,
                    first_seen_at=row["first_seen_at"],
                    last_seen_at=row["last_seen_at"],
                    superseded_by=row["superseded_by"],
                    similarity=float(row["similarity"]) if row["similarity"] else None,
                )
            )

        logger.debug(
            "entities_retrieved", count=len(entities),
            query_preview=query[:50],
        )
        return entities

    async def fetch_user_instructions(self, *, user_id: str) -> list[CuratedMemory]:
        """Always-on active curated user_profile + playbook for the fragment."""
        if self._curated is None:
            return []
        profile, playbook = await asyncio.gather(
            self._curated.list_for_user(
                user_id=user_id, memory_type="user_profile", limit=10
            ),
            self._curated.list_for_user(
                user_id=user_id, memory_type="playbook", limit=10
            ),
        )
        return [*profile, *playbook]

    async def _retrieve_curated_for_context(
        self,
        *,
        user_id: str,
        query: str,
        similar_k: int = 5,
        profile_k: int = 3,
    ) -> list[CuratedMemory]:  # type: ignore[name-defined]
        """Fetch curated memories for ``MemoryContext`` and mark them touched.

        Combines two reads:
        - ``retrieve_similar`` over the active set so query-relevant
          memories of *any* type surface (matches CC's vector pass).
        - ``list_for_user(memory_type='user_profile')`` so long-lived user
          framing is always present even when the current query doesn't
          look like the original profile statement (matches CC's manifest
          pin for ``user`` memories).

        Deduplicates by id and bumps ``last_referenced_at`` for everything
        that ends up in the returned list. Empty list when the curated
        layer is disabled.
        """
        if self._curated is None:
            return []

        similar_task = asyncio.create_task(
            self._curated.retrieve_similar(
                user_id=user_id, query_text=query, k=similar_k
            )
        )
        profile_task = asyncio.create_task(
            self._curated.list_for_user(
                user_id=user_id,
                memory_type="user_profile",
                limit=profile_k,
            )
        )
        similar, profile = await asyncio.gather(similar_task, profile_task)

        seen_ids: set = set()
        merged: list[CuratedMemory] = []  # type: ignore[name-defined]
        # similar comes first so query-relevance wins ordering ties.
        for memory in (*similar, *profile):
            if memory.id in seen_ids:
                continue
            seen_ids.add(memory.id)
            merged.append(memory)

        if merged:
            await self._curated.touch_referenced([m.id for m in merged])

        return merged

    async def _retrieve_dream_profile_for_context(
        self,
        *,
        user_id: str,
    ) -> tuple[str | None, str | None]:
        """Fetch the current Dream profile document for prompt context.

        Revisions and evidence payloads intentionally stay out of chat context.
        """
        try:
            from vestry.infrastructure.rag.dream_profile import DreamProfileService

            profile = await DreamProfileService(memory_service=self).get_current(
                user_id=user_id
            )
        except Exception as exc:
            logger.warning("dream_profile_context_retrieval_failed", error=str(exc))
            return None, None
        if not profile.exists:
            return None, None
        if not profile.content_markdown.strip():
            return profile.title, None
        return profile.title, profile.content_markdown

    async def retrieve_context_tiered(
        self,
        session_id: str,
        query: str,
        session_limit: int = 5,
        similar_limit: int = 3,
        similarity_threshold: float = 0.5,
        digest_limit: int = 3,
        entity_limit: int = 10,
        *,
        user_id: str | None = None,
    ) -> MemoryContext:
        """
        Three-tier retrieval: short + long + entity → MemoryContext.

        Combines:
        1. Short-term: current session interactions from rag_memory_short
        2. Long-term: time-decayed session digests from rag_memory_long
        3. Entity: relevant financial entities from rag_memory_entity
        4. Similar: legacy cross-session similarity (rag_conversations fallback)
        """
        # 1. Current session from the active branch chain. The short-term table
        # does not own branch visibility, so it must not feed hidden paths back
        # into the model after edit/regenerate.
        owner = user_id or self._default_user_id
        session_history = await self.get_active_session_history(
            session_id,
            limit=session_limit,
            user_id=owner,
        )
        session_history = _filter_session_context_interactions(session_history)
        # Fallback to flat conversations only when no active chain exists.
        if not session_history:
            session_history = await self.retrieve_session_history(
                session_id, limit=session_limit, user_id=owner
            )
            session_history = _filter_session_context_interactions(session_history)

        # 2. Past session digests (time-decayed)
        digests = await self.retrieve_digests(
            query, k=digest_limit, exclude_session_id=session_id, user_id=owner
        )

        # 3. Known entities
        entities = await self.retrieve_entities(query, k=entity_limit, user_id=owner)

        # 4. Similar interactions (cross-session, lower priority with tiered)
        similar_filtered: list[Interaction] = []
        if similar_limit > 0:
            similar = await self.retrieve_similar(
                query, k=similar_limit, exclude_session_id=session_id, user_id=owner
            )
            similar_filtered = [
                i for i in similar
                if i.similarity is not None and i.similarity >= similarity_threshold
            ]

        # 5. Curated memories (PR2). When _curated is None this returns []
        # and ``MemoryContext.curated_memories`` stays empty — same as
        # pre-PR2 behavior.
        curated_memories = await self._retrieve_curated_for_context(
            user_id=owner,
            query=query,
        )
        dream_profile_title, dream_profile_markdown = (
            await self._retrieve_dream_profile_for_context(user_id=owner)
        )

        context = MemoryContext(
            session_interactions=session_history,
            similar_interactions=similar_filtered,
            session_digests=digests,
            known_entities=entities,
            curated_memories=curated_memories,
            dream_profile_title=dream_profile_title,
            dream_profile_markdown=dream_profile_markdown,
        )

        logger.info(
            "tiered_context_retrieved",
            session_id=session_id,
            session_count=len(session_history),
            digest_count=len(digests),
            entity_count=len(entities),
            similar_count=len(similar_filtered),
            curated_count=len(curated_memories),
            dream_profile_present=bool(dream_profile_markdown),
            is_empty=context.is_empty,
        )

        return context

    async def get_user_skill_preferences(self, actor: str) -> dict[str, Any] | None:
        """Return stored skill preference payload for actor, or None if unset."""
        actor_key = actor.strip()
        if not actor_key:
            return None
        async with self._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT payload
                FROM rag_user_skill_preferences
                WHERE actor = $1
                """,
                actor_key,
            )
        if row is None:
            return None
        raw = self._parse_jsonb(row["payload"])
        return raw if isinstance(raw, dict) else None

    async def upsert_user_skill_preferences(
        self,
        actor: str,
        payload: dict[str, Any],
    ) -> None:
        """Persist skill preferences JSON for actor (merge is caller's responsibility)."""
        actor_key = actor.strip()
        if not actor_key:
            raise ValueError("actor is required for skill preferences")
        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_user_skill_preferences (actor, payload, updated_at)
                VALUES ($1, $2::jsonb, NOW())
                ON CONFLICT (actor) DO UPDATE SET
                    payload = EXCLUDED.payload,
                    updated_at = NOW()
                """,
                actor_key,
                json.dumps(payload),
            )

    async def get_user_model_preferences(self, actor: str) -> dict[str, Any] | None:
        """Return stored model-preference payload for actor, or None if unset."""
        actor_key = actor.strip()
        if not actor_key:
            return None
        async with self._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT payload
                FROM rag_user_model_preferences
                WHERE actor = $1
                """,
                actor_key,
            )
        if row is None:
            return None
        raw = self._parse_jsonb(row["payload"])
        return raw if isinstance(raw, dict) else None

    async def upsert_user_model_preferences(
        self,
        actor: str,
        payload: dict[str, Any],
    ) -> None:
        """Persist model preferences JSON for actor."""
        actor_key = actor.strip()
        if not actor_key:
            raise ValueError("actor is required for model preferences")
        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_user_model_preferences (actor, payload, updated_at)
                VALUES ($1, $2::jsonb, NOW())
                ON CONFLICT (actor) DO UPDATE SET
                    payload = EXCLUDED.payload,
                    updated_at = NOW()
                """,
                actor_key,
                json.dumps(payload),
            )

    async def count_short_interactions(self, session_id: str) -> int:
        """Count active (non-expired) interactions in rag_memory_short for a session."""
        async with self._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT COUNT(*) as cnt FROM rag_memory_short
                WHERE session_id = $1
                  AND expires_at > NOW()
                  AND COALESCE(interaction_kind, 'chat_turn') = 'chat_turn'
                """,
                session_id,
            )
        return row["cnt"] if row else 0

    async def delete_session(self, session_id: str, *, user_id: str | None = None) -> int:
        """
        Delete all interactions and metadata for a session.

        Args:
            session_id: The session to delete

        Returns:
            Number of rows deleted from rag_conversations
        """
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            if self._use_tiered:
                await conn.execute(
                    """
                    DELETE FROM rag_memory_entity AS e
                    WHERE e.source_session_id = $1
                      AND EXISTS (
                        SELECT 1
                        FROM rag_session_meta AS m
                        WHERE m.session_id = e.source_session_id
                          AND m.user_id = $2
                      )
                    """,
                    session_id,
                    owner,
                )
                await conn.execute(
                    """
                    DELETE FROM rag_memory_short AS s
                    WHERE s.session_id = $1
                      AND EXISTS (
                        SELECT 1
                        FROM rag_session_meta AS m
                        WHERE m.session_id = s.session_id
                          AND m.user_id = $2
                      )
                    """,
                    session_id,
                    owner,
                )
                await conn.execute(
                    """
                    DELETE FROM rag_memory_long AS l
                    WHERE l.session_id = $1
                      AND EXISTS (
                        SELECT 1
                        FROM rag_session_meta AS m
                        WHERE m.session_id = l.session_id
                          AND m.user_id = $2
                      )
                    """,
                    session_id,
                    owner,
                )
            # The event log is the source of both transcript replay and unread
            # attention. It belongs to the session lifecycle and must not
            # survive a user-owned session deletion.
            await conn.execute(
                """
                DELETE FROM chat_run_events
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM rag_session_meta
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            result = await conn.execute(
                """
                DELETE FROM rag_conversations
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )

        deleted = int(result.split()[-1])
        logger.info(
            "session_deleted",
            session_id=session_id,
            deleted_count=deleted,
        )
        return deleted

    async def update_session_organization(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
        is_pinned: bool | None = None,
        is_archived: bool | None = None,
    ) -> dict[str, Any] | None:
        """Update owner-scoped list organization without changing chat activity."""
        if is_pinned is None and is_archived is None:
            raise ValueError("At least one session organization field is required")

        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            async with conn.transaction():
                # Older sessions may predate rag_session_meta. Hydrate only
                # from an interaction owned by this exact user; a conflicting
                # session id owned elsewhere remains untouched.
                await conn.execute(
                    """
                    INSERT INTO rag_session_meta (
                        session_id, user_id, title, title_status,
                        title_source, updated_at
                    )
                    SELECT
                        $1, $2, '', 'pending', 'fallback', MAX(created_at)
                    FROM rag_conversations
                    WHERE session_id = $1 AND user_id = $2
                    HAVING COUNT(*) > 0
                    ON CONFLICT (session_id) DO NOTHING
                    """,
                    session_id,
                    owner,
                )
                row = await conn.fetchrow(
                    """
                    UPDATE rag_session_meta
                    SET
                        is_pinned = CASE
                            WHEN $4::boolean IS TRUE THEN FALSE
                            WHEN $4::boolean IS FALSE
                             AND archived_at IS NOT NULL THEN FALSE
                            WHEN archived_at IS NOT NULL
                             AND $4::boolean IS NULL THEN FALSE
                            WHEN $3::boolean IS NOT NULL THEN $3::boolean
                            ELSE is_pinned
                        END,
                        archived_at = CASE
                            WHEN $4::boolean IS TRUE
                            THEN COALESCE(archived_at, NOW())
                            WHEN $4::boolean IS FALSE THEN NULL
                            ELSE archived_at
                        END
                    WHERE session_id = $1 AND user_id = $2
                    RETURNING session_id, is_pinned, archived_at, updated_at
                    """,
                    session_id,
                    owner,
                    is_pinned,
                    is_archived,
                )
        return dict(row) if row is not None else None

    async def upsert_session_title(
        self,
        session_id: str,
        title: str,
        *,
        user_id: str | None = None,
        title_status: str = "ready",
        title_source: str = "manual",
        title_error: str | None = None,
    ) -> None:
        """Set or update the user-visible title for a session."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            await conn.execute(
                """
                INSERT INTO rag_session_meta (
                    session_id, user_id, title, title_status, title_source,
                    title_error, title_updated_at, updated_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, NOW(), NOW())
                ON CONFLICT (session_id) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    title = EXCLUDED.title,
                    title_status = EXCLUDED.title_status,
                    title_source = EXCLUDED.title_source,
                    title_error = EXCLUDED.title_error,
                    title_updated_at = NOW(),
                    updated_at = NOW()
                WHERE rag_session_meta.user_id = EXCLUDED.user_id
                """,
                session_id,
                owner,
                title,
                title_status,
                title_source,
                title_error,
            )
        logger.info("session_title_upserted", session_id=session_id)

    async def get_session_titles_for_ids(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> dict[str, str]:
        """Return user-visible titles for the given session ids."""
        if not session_ids:
            return {}
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            rows = await conn.fetch(
                """
                SELECT
                    session_id,
                    CASE
                        WHEN (
                            source_kind = 'automation'
                            OR session_id LIKE 'automation:%'
                            OR session_id LIKE 'automation-attempt-session:%'
                        )
                         AND COALESCE(title_source, '') <> 'manual'
                        THEN COALESCE(
                            NULLIF(BTRIM(automation_name), ''),
                            NULLIF(
                                BTRIM(
                                    REGEXP_REPLACE(
                                        title,
                                        $3,
                                        ''
                                    )
                                ),
                                ''
                            ),
                            title
                        )
                        ELSE title
                    END AS title
                FROM rag_session_meta
                WHERE session_id = ANY($1::text[]) AND user_id = $2
                """,
                session_ids,
                owner,
                _AUTOMATION_TITLE_SUFFIX_PATTERN,
            )
        return {row["session_id"]: row["title"] for row in rows}

    async def get_session_title_lookup_for_ids(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> tuple[dict[str, str], dict[str, dict[str, str | None]]]:
        """Return user-visible titles and metadata from one DB snapshot."""
        if not session_ids:
            return {}, {}
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            rows = await conn.fetch(
                """
                SELECT
                    session_id,
                    CASE
                        WHEN (
                            source_kind = 'automation'
                            OR session_id LIKE 'automation:%'
                            OR session_id LIKE 'automation-attempt-session:%'
                        )
                         AND COALESCE(title_source, '') <> 'manual'
                        THEN COALESCE(
                            NULLIF(BTRIM(automation_name), ''),
                            NULLIF(
                                BTRIM(
                                    REGEXP_REPLACE(
                                        title,
                                        $3,
                                        ''
                                    )
                                ),
                                ''
                            ),
                            title
                        )
                        ELSE title
                    END AS title,
                    COALESCE(title_status, 'ready') AS title_status,
                    COALESCE(title_source, 'manual') AS title_source,
                    title_error,
                    title_updated_at
                FROM rag_session_meta
                WHERE session_id = ANY($1::text[]) AND user_id = $2
                """,
                session_ids,
                owner,
                _AUTOMATION_TITLE_SUFFIX_PATTERN,
            )
        titles: dict[str, str] = {}
        statuses: dict[str, dict[str, str | None]] = {}
        for row in rows:
            session_id = row["session_id"]
            title = row["title"]
            if isinstance(title, str) and title.strip():
                titles[session_id] = title
            updated_at = row["title_updated_at"]
            statuses[session_id] = {
                "title_status": row["title_status"],
                "title_source": row["title_source"],
                "title_error": row["title_error"],
                "title_updated_at": (
                    updated_at.isoformat() if updated_at is not None else None
                ),
            }
        return titles, statuses

    async def get_session_summaries(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
        archived: bool = False,
    ) -> list[dict[str, Any]]:
        """Return SSOT rows for the chat history list."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            rows = await conn.fetch(
                """
                WITH combined_activity AS (
                    SELECT session_id, created_at AS last_activity
                    FROM rag_conversations
                    WHERE user_id = $2
                    UNION ALL
                    SELECT session_id, updated_at AS last_activity
                    FROM rag_session_meta
                    WHERE user_id = $2
                    UNION ALL
                    SELECT s.session_id, s.created_at AS last_activity
                    FROM rag_memory_short s
                    JOIN rag_session_meta m ON m.session_id = s.session_id
                    WHERE m.user_id = $2
                      AND s.expires_at > NOW()
                ),
                activity_totals AS (
                    SELECT session_id, MAX(last_activity) AS last_activity_at
                    FROM combined_activity
                    GROUP BY session_id
                ),
                activity AS (
                    SELECT totals.session_id, totals.last_activity_at
                    FROM activity_totals AS totals
                    LEFT JOIN rag_session_meta AS list_meta
                      ON list_meta.session_id = totals.session_id
                     AND list_meta.user_id = $2
                    WHERE (
                        $3::boolean = TRUE AND list_meta.archived_at IS NOT NULL
                    ) OR (
                        $3::boolean = FALSE AND list_meta.archived_at IS NULL
                    )
                    ORDER BY CASE
                        WHEN $3::boolean THEN list_meta.archived_at
                        ELSE totals.last_activity_at
                    END DESC
                    LIMIT $1
                ),
                proposal_kinds AS (
                    SELECT
                        c.session_id,
                        ARRAY_AGG(DISTINCT proposal_group->>'kind') AS kinds
                    FROM rag_conversations c
                    JOIN activity a ON a.session_id = c.session_id
                    CROSS JOIN LATERAL jsonb_array_elements(
                        COALESCE(c.interaction_metadata->'proposal_groups', '[]'::jsonb)
                    ) AS proposal_group
                    WHERE c.user_id = $2
                      AND COALESCE(c.interaction_kind, 'chat_turn') = 'chat_turn'
                      AND NULLIF(proposal_group->>'group_id', '') IS NOT NULL
                      AND NULLIF(proposal_group->>'kind', '') IS NOT NULL
                    GROUP BY c.session_id
                )
                SELECT
                    a.session_id,
                    a.last_activity_at,
                    CASE
                        WHEN (
                            m.source_kind = 'automation'
                            OR a.session_id LIKE 'automation:%'
                            OR a.session_id LIKE 'automation-attempt-session:%'
                        )
                         AND COALESCE(m.title_source, '') <> 'manual'
                        THEN COALESCE(
                            NULLIF(BTRIM(m.automation_name), ''),
                            NULLIF(
                                BTRIM(
                                    REGEXP_REPLACE(
                                        m.title,
                                        $4,
                                        ''
                                    )
                                ),
                                ''
                            ),
                            m.title
                        )
                        ELSE m.title
                    END AS title,
                    COALESCE(m.title_status, 'ready') AS title_status,
                    COALESCE(m.title_source, 'fallback') AS title_source,
                    m.title_error,
                    m.title_updated_at,
                    m.source_kind,
                    m.automation_id,
                    m.automation_name,
                    m.automation_run_id,
                    m.automation_attempt_id,
                    CASE
                        WHEN m.source_kind = 'automation'
                         AND m.automation_run_id IS NOT NULL
                        THEN EXISTS (
                            SELECT 1
                            FROM memory.automation_runs run
                            WHERE run.id::text = m.automation_run_id
                              AND run.user_id = $2
                              AND run.status IN ('queued', 'running', 'needs_approval')
                        )
                        ELSE FALSE
                    END AS is_processing,
                    CASE
                        WHEN m.source_kind = 'automation'
                         AND m.automation_id IS NOT NULL
                        THEN NOT EXISTS (
                            SELECT 1
                            FROM memory.automations definition
                            WHERE definition.id::text = m.automation_id
                              AND definition.user_id = $2
                        )
                        ELSE FALSE
                    END AS automation_deleted,
                    COALESCE(m.is_pinned, FALSE) AS is_pinned,
                    m.archived_at,
                    COALESCE(pk.kinds, ARRAY[]::text[]) AS proposal_kinds
                FROM activity a
                LEFT JOIN rag_session_meta m
                  ON m.session_id = a.session_id
                 AND m.user_id = $2
                LEFT JOIN proposal_kinds pk ON pk.session_id = a.session_id
                ORDER BY CASE
                    WHEN $3::boolean THEN m.archived_at
                    ELSE a.last_activity_at
                END DESC
                """,
                limit,
                owner,
                archived,
                _AUTOMATION_TITLE_SUFFIX_PATTERN,
            )

        summaries: list[dict[str, Any]] = []
        for row in rows:
            title_updated_at = row["title_updated_at"]
            last_activity_at = row["last_activity_at"]
            archived_at = row.get("archived_at")
            summaries.append(
                {
                    "session_id": row["session_id"],
                    "title": row["title"],
                    "title_status": row["title_status"],
                    "title_source": row["title_source"],
                    "title_error": row["title_error"],
                    "title_updated_at": (
                        title_updated_at.isoformat()
                        if title_updated_at is not None
                        else None
                    ),
                    "last_activity_at": (
                        last_activity_at.isoformat()
                        if last_activity_at is not None
                        else None
                    ),
                    "proposal_kinds": sorted(
                        kind for kind in (row["proposal_kinds"] or []) if kind
                    ),
                    "source_kind": row.get("source_kind"),
                    "automation_id": row.get("automation_id"),
                    "automation_name": row.get("automation_name"),
                    "automation_run_id": row.get("automation_run_id"),
                    "automation_attempt_id": row.get("automation_attempt_id"),
                    "is_processing": bool(row.get("is_processing", False)),
                    "automation_deleted": bool(
                        row.get("automation_deleted", False)
                    ),
                    "is_pinned": bool(row.get("is_pinned", False)),
                    "archived_at": (
                        archived_at.isoformat() if archived_at is not None else None
                    ),
                }
            )
        return summaries

    async def get_session_title_statuses_for_ids(
        self,
        session_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> dict[str, dict[str, str | None]]:
        """Return title metadata for the given session ids."""
        if not session_ids:
            return {}
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            rows = await conn.fetch(
                """
                SELECT
                    session_id,
                    COALESCE(title_status, 'ready') AS title_status,
                    COALESCE(title_source, 'manual') AS title_source,
                    title_error,
                    title_updated_at
                FROM rag_session_meta
                WHERE session_id = ANY($1::text[]) AND user_id = $2
                """,
                session_ids,
                owner,
            )
        statuses: dict[str, dict[str, str | None]] = {}
        for row in rows:
            updated_at = row["title_updated_at"]
            statuses[row["session_id"]] = {
                "title_status": row["title_status"],
                "title_source": row["title_source"],
                "title_error": row["title_error"],
                "title_updated_at": (
                    updated_at.isoformat() if updated_at is not None else None
                ),
            }
        return statuses

    async def prepare_session_title_generation(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> bool:
        """Mark an eligible first-turn session as pending title generation."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            row = await conn.fetchrow(
                """
                WITH completed_turns AS (
                    SELECT COUNT(*) AS cnt
                    FROM rag_conversations
                    WHERE session_id = $1
                      AND user_id = $2
                      AND COALESCE(interaction_kind, 'chat_turn') = 'chat_turn'
                      AND success IS TRUE
                ),
                updated AS (
                    UPDATE rag_session_meta
                    SET
                        title_status = 'pending',
                        title_source = 'auto',
                        title_error = NULL,
                        title_updated_at = NOW(),
                        updated_at = NOW()
                    WHERE session_id = $1
                      AND user_id = $2
                      AND (SELECT cnt FROM completed_turns) = 0
                      AND COALESCE(title_source, '') <> 'manual'
                      AND (
                        COALESCE(title, '') = ''
                        OR COALESCE(title_status, '') IN ('', 'pending', 'failed')
                      )
                    RETURNING 1
                )
                SELECT EXISTS(SELECT 1 FROM updated) AS did_update
                """,
                session_id,
                owner,
            )
        return bool(row and row["did_update"])

    async def complete_session_title_generation(
        self,
        session_id: str,
        *,
        title: str,
        title_status: str,
        title_source: str,
        title_error: str | None,
        user_id: str | None = None,
    ) -> bool:
        """Write generated title output unless a manual title won the race."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            row = await conn.fetchrow(
                """
                INSERT INTO rag_session_meta (
                    session_id, user_id, title, title_status, title_source,
                    title_error, title_updated_at, updated_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, NOW(), NOW())
                ON CONFLICT (session_id) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    title = EXCLUDED.title,
                    title_status = EXCLUDED.title_status,
                    title_source = EXCLUDED.title_source,
                    title_error = EXCLUDED.title_error,
                    title_updated_at = NOW(),
                    updated_at = NOW()
                WHERE rag_session_meta.user_id = EXCLUDED.user_id
                  AND COALESCE(rag_session_meta.title_source, '') <> 'manual'
                  AND (
                    COALESCE(rag_session_meta.title, '') = ''
                    OR COALESCE(rag_session_meta.title_status, '') IN ('pending', 'failed')
                  )
                RETURNING 1 AS did_write
                """,
                session_id,
                owner,
                title,
                title_status,
                title_source,
                title_error,
            )
        return bool(row and row["did_write"])

    async def fail_session_title_generation(
        self,
        session_id: str,
        *,
        title_error: str,
        user_id: str | None = None,
    ) -> bool:
        """Mark a pending auto title as failed so the UI stops showing pending."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            row = await conn.fetchrow(
                """
                UPDATE rag_session_meta
                SET
                    title_status = 'failed',
                    title_source = 'fallback',
                    title_error = $3,
                    title_updated_at = NOW(),
                    updated_at = NOW()
                WHERE session_id = $1
                  AND user_id = $2
                  AND COALESCE(title_source, '') <> 'manual'
                  AND COALESCE(title_status, '') = 'pending'
                RETURNING 1 AS did_write
                """,
                session_id,
                owner,
                title_error,
            )
        return bool(row and row["did_write"])

    async def list_session_title_backfill_candidates(
        self,
        *,
        limit: int,
        user_id: str | None = None,
    ) -> list[dict[str, str]]:
        """Return recent sessions whose titles can be safely auto-backfilled."""
        if limit <= 0:
            limit = 100
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            rows = await conn.fetch(
                """
                WITH ranked_sessions AS (
                    SELECT
                        c.session_id,
                        MAX(c.created_at) AS last_activity
                    FROM rag_conversations AS c
                    LEFT JOIN rag_session_meta AS m
                        ON m.session_id = c.session_id
                    WHERE c.user_id = $2
                      AND COALESCE(c.interaction_kind, 'chat_turn') = 'chat_turn'
                      AND c.success IS TRUE
                      AND COALESCE(m.title_source, '') <> 'manual'
                      AND COALESCE(m.title, '') = ''
                    GROUP BY c.session_id
                    ORDER BY last_activity DESC
                    LIMIT $1
                ),
                first_turn AS (
                    SELECT DISTINCT ON (c.session_id)
                        c.session_id,
                        c.query AS first_user_query,
                        COALESCE(
                            c.response_summary,
                            c.markdown,
                            ''
                        ) AS assistant_response_excerpt
                    FROM rag_conversations AS c
                    JOIN ranked_sessions AS r
                        ON r.session_id = c.session_id
                    WHERE c.user_id = $2
                      AND COALESCE(c.interaction_kind, 'chat_turn') = 'chat_turn'
                      AND c.success IS TRUE
                    ORDER BY c.session_id, c.created_at ASC
                )
                SELECT
                    f.session_id,
                    f.first_user_query,
                    f.assistant_response_excerpt
                FROM first_turn AS f
                JOIN ranked_sessions AS r
                    ON r.session_id = f.session_id
                ORDER BY r.last_activity DESC
                """,
                limit,
                owner,
            )
        return [
            {
                "session_id": str(row["session_id"]),
                "first_user_query": str(row["first_user_query"] or ""),
                "assistant_response_excerpt": str(
                    row["assistant_response_excerpt"] or ""
                ),
            }
            for row in rows
        ]

    async def count_interactions(self, session_id: str | None = None) -> int:
        """
        Count interactions, optionally filtered by session.

        Args:
            session_id: Optional session filter

        Returns:
            Number of interactions
        """
        async with self._connection() as conn:
            if session_id:
                row = await conn.fetchrow(
                    "SELECT COUNT(*) as cnt FROM rag_conversations WHERE session_id = $1",
                    session_id,
                )
            else:
                row = await conn.fetchrow(
                    "SELECT COUNT(*) as cnt FROM rag_conversations"
                )

        return row["cnt"] if row else 0

    async def get_session_ids(
        self,
        limit: int = 100,
        *,
        user_id: str | None = None,
    ) -> list[str]:
        """
        Get list of distinct session IDs, ordered by most recent activity.

        Args:
            limit: Maximum number of sessions to return

        Returns:
            List of session IDs
        """
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            rows = await conn.fetch(
                """
                SELECT session_id, MAX(last_activity) AS last_activity
                FROM (
                    SELECT session_id, created_at AS last_activity
                    FROM rag_conversations
                    WHERE user_id = $2
                    UNION ALL
                    SELECT session_id, updated_at AS last_activity
                    FROM rag_session_meta
                    WHERE user_id = $2
                ) AS combined
                GROUP BY session_id
                ORDER BY last_activity DESC
                LIMIT $1
                """,
                limit,
                owner,
            )

        session_ids = [row["session_id"] for row in rows]
        return session_ids

    async def register_session(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
        title: str | None = None,
        source_kind: str | None = None,
        automation_id: str | None = None,
        automation_name: str | None = None,
        automation_run_id: str | None = None,
        automation_attempt_id: str | None = None,
    ) -> None:
        """Register a session in ``rag_session_meta`` at turn start.

        The history list (``get_session_ids``) unions ``rag_conversations`` and
        ``rag_session_meta``. Interaction rows are only written when a turn
        completes, so without an early registration a brand-new or still-running
        session is invisible in the sidebar until it finishes. Registering the
        session row here makes it appear immediately.

        Owner resolution mirrors ``store_interaction`` so a running session is
        scoped to the same user as its eventual completed interaction.
        """
        owner = get_ledger_owner_user_id() or user_id or self._default_user_id
        async with self._connection() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO rag_session_meta (
                    session_id, user_id, title, title_status, title_source,
                    title_updated_at, source_kind, automation_id,
                    automation_name, automation_run_id, automation_attempt_id,
                    updated_at
                )
                VALUES (
                    $1, $2, COALESCE($3, ''),
                    CASE WHEN $3::text IS NULL THEN 'pending' ELSE 'ready' END,
                    CASE WHEN $3::text IS NULL THEN 'fallback' ELSE 'auto' END,
                    CASE WHEN $3::text IS NULL THEN NULL ELSE NOW() END,
                    $4, $5, $6, $7, $8, NOW()
                )
                ON CONFLICT (session_id) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    title = CASE
                        WHEN EXCLUDED.title <> '' THEN EXCLUDED.title
                        ELSE rag_session_meta.title
                    END,
                    title_status = CASE
                        WHEN EXCLUDED.title <> '' THEN 'ready'
                        ELSE rag_session_meta.title_status
                    END,
                    title_source = CASE
                        WHEN EXCLUDED.title <> '' THEN 'auto'
                        ELSE rag_session_meta.title_source
                    END,
                    title_updated_at = CASE
                        WHEN EXCLUDED.title <> '' THEN NOW()
                        ELSE rag_session_meta.title_updated_at
                    END,
                    source_kind = COALESCE(
                        EXCLUDED.source_kind,
                        rag_session_meta.source_kind
                    ),
                    automation_id = COALESCE(
                        EXCLUDED.automation_id,
                        rag_session_meta.automation_id
                    ),
                    automation_name = COALESCE(
                        EXCLUDED.automation_name,
                        rag_session_meta.automation_name
                    ),
                    automation_run_id = COALESCE(
                        EXCLUDED.automation_run_id,
                        rag_session_meta.automation_run_id
                    ),
                    automation_attempt_id = COALESCE(
                        EXCLUDED.automation_attempt_id,
                        rag_session_meta.automation_attempt_id
                    ),
                    updated_at = NOW()
                WHERE rag_session_meta.user_id = EXCLUDED.user_id
                """,
                session_id,
                owner,
                title,
                source_kind,
                automation_id,
                automation_name,
                automation_run_id,
                automation_attempt_id,
            )
            await conn.execute(
                """
                INSERT INTO chat_session_read_cursors (
                    user_id, session_id, last_read_global_seq, updated_at
                )
                SELECT user_id, session_id, 0, NOW()
                FROM rag_session_meta
                WHERE session_id = $1 AND user_id = $2
                ON CONFLICT (user_id, session_id) DO NOTHING
                """,
                session_id,
                owner,
            )
