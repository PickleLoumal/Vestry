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
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

import asyncpg

from vestry.application.services.session_read_state import (
    ATTENTION_SIDECAR_METHODS,
    ATTENTION_TURN_STATUSES,
)
from vestry.attribution.contracts import (
    AnswerDocument,
    AttributedAnswer,
    AttributionGraphSnapshot,
)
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

if TYPE_CHECKING:
    from vestry.attribution.evaluation import ShadowEvaluationResult
    from vestry.attribution.observability import (
        AttributionEvaluationAggregate,
        AttributionEvaluationPage,
        AttributionEvaluationRecord,
    )
    from vestry.attribution.posthoc_verification import (
        PostHocVerificationRecord,
        PostHocVerificationResult,
    )
    from vestry.attribution.source_snapshot import (
        ToolResultProofRef,
        ToolResultSnapshot,
    )
    from vestry.infrastructure.rag.curated import CuratedMemoryService

logger = get_logger(__name__)
INTERACTION_FEEDBACK_UPVOTE_BOOST = 0.08
INTERACTION_FEEDBACK_DOWNVOTE_PENALTY = 0.20
_AUTOMATION_TITLE_SUFFIX_PATTERN = (
    r"([[:space:]]*·[[:space:]]*[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"[[:space:]]+[0-9]{2}:[0-9]{2}[[:space:]]+[A-Za-z0-9_/+-]+)?"
    r"[[:space:]]*·[[:space:]]*Attempt[[:space:]]+[0-9]+[[:space:]]*$"
)
_UUID_PATTERN = (
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
    r"[0-9a-f]{4}-[0-9a-f]{12}$"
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


# gen_random_uuid() is core since PG13. pgcrypto is required for archive
# checksums (`public.digest`) and is provisioned into the embedded desktop
# PostgreSQL tree the same way as pg_trgm.
_PGCRYPTO_SQL = "CREATE EXTENSION IF NOT EXISTS pgcrypto;"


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
        notification_dsn: str | None = None,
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
            notification_dsn: Direct or session-pooler DSN reserved for
                PostgreSQL LISTEN. Explicit ``dsn`` values reuse that endpoint.
        """
        settings = get_settings()
        self._dsn = dsn or settings.rag_dsn
        if notification_dsn is not None:
            self._notification_dsn = notification_dsn
        elif dsn is not None or settings.rag_db_mode != "cloud":
            self._notification_dsn = self._dsn
        else:
            self._notification_dsn = settings.rag_db_notification_dsn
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

        if use_voyage_embeddings:
            self._embedder = VoyageEmbeddingFunction()
        else:
            self._embedder = None

        self._pool: asyncpg.Pool | None = None
        self._table_ensured: bool = False
        self._tiered_tables_ensured: bool = False
        self._accounting_barrier_schema_ensured: bool = False
        self._schema_bootstrap_lock = asyncio.Lock()

    async def initialize(self) -> None:
        """
        Initialize the connection pool and establish the complete schema.

        Call this once at application startup.
        """
        async with self._connection():
            pass
        if self._schema_bootstrap_enabled:
            from vestry.infrastructure.rag.chat_hardcut_migration import (
                migrate_assistant_phase_hardcut,
                migrate_canonical_replay_order,
                migrate_legacy_chat_hardcut,
            )

            phase_report = await migrate_assistant_phase_hardcut(self)
            if phase_report.applied:
                logger.info(
                    "assistant_phase_hardcut_completed",
                    archived_run_count=phase_report.archived_run_count,
                    archived_row_count=phase_report.archived_row_count,
                    prior_destructive_cutover=(
                        phase_report.prior_destructive_cutover
                    ),
                )
            migrated = await migrate_legacy_chat_hardcut(self)
            if migrated:
                logger.info("canonical_chat_hardcut_completed")
            replay_repaired = await migrate_canonical_replay_order(self)
            if replay_repaired:
                logger.info("canonical_chat_replay_order_repaired")
            from vestry.infrastructure.rag.deepseek_reasoning_migration import (
                migrate_deepseek_reasoning_effort,
            )

            if await migrate_deepseek_reasoning_effort(self):
                logger.info("deepseek_reasoning_effort_cutover_completed")
            from vestry.infrastructure.rag.automation_model_mode_migration import (
                migrate_automation_model_modes,
            )

            if await migrate_automation_model_modes(self):
                logger.info("automation_model_mode_hardcut_completed")
            from vestry.infrastructure.rag.deepseek_flash_vision_migration import (
                migrate_deepseek_flash_vision,
            )

            if await migrate_deepseek_flash_vision(self):
                logger.info("deepseek_flash_vision_hardcut_completed")
            from vestry.infrastructure.rag.responses_loop_state_migration import (
                migrate_responses_loop_state_v10,
                migrate_responses_loop_state_v11,
                migrate_responses_loop_state_v12,
                migrate_responses_loop_state_v13,
            )

            if await migrate_responses_loop_state_v10(self):
                logger.info("responses_loop_state_v10_hardcut_completed")
            if await migrate_responses_loop_state_v11(self):
                logger.info("responses_loop_state_v11_hardcut_completed")
            if await migrate_responses_loop_state_v12(self):
                logger.info("responses_loop_state_v12_migration_completed")
            if await migrate_responses_loop_state_v13(self):
                logger.info("responses_loop_state_v13_migration_completed")
            from vestry.infrastructure.rag.goal_automation_capability_migration import (
                migrate_goal_automation_capabilities,
            )

            if await migrate_goal_automation_capabilities(self):
                logger.info("goal_automation_capability_hardcut_completed")
        logger.info("memory_service_initialized", dsn=self._dsn.split("@")[-1])

    async def _create_table_if_needed(self, conn: asyncpg.Connection) -> None:
        """Create the rag_conversations table if it doesn't exist."""
        # Enable pgvector extension
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        await conn.execute(_PGCRYPTO_SQL)

        # Create conversations table
        await conn.execute(f"""
            CREATE TABLE IF NOT EXISTS rag_conversations (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                session_id TEXT NOT NULL,
                query TEXT NOT NULL,
                response_summary TEXT NOT NULL,
                tools_used TEXT[] DEFAULT '{{}}',
                output_schema TEXT,
                answer_plain_text TEXT,
                thinking_steps JSONB,
                thinking_start_ms BIGINT,
                interaction_kind TEXT,
                interaction_metadata JSONB,
                tool_permissions JSONB,
                document JSONB,
                attribution JSONB,
                embedding vector({self._embedding_dim}),
                success BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS user_id TEXT
        """)

        # Search projection derived from AnswerDocument.plain_text.
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS answer_plain_text TEXT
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

        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS document JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
            ADD COLUMN IF NOT EXISTS attribution JSONB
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
                DROP CONSTRAINT IF EXISTS rag_conversations_attribution_pair,
                DROP CONSTRAINT IF EXISTS rag_conversations_successful_answer
        """)
        await conn.execute("""
            ALTER TABLE rag_conversations
                ADD CONSTRAINT rag_conversations_attribution_pair CHECK (
                    (document IS NULL) = (attribution IS NULL)
                    AND (
                        document IS NULL
                        OR (
                            document @> '{"schema_version": 2}'::jsonb
                            AND attribution @> '{"schema_version": 2}'::jsonb
                            AND document->>'document_id' = attribution->>'document_id'
                            AND document->>'revision' = attribution->>'revision'
                        )
                    )
                ) NOT VALID,
                ADD CONSTRAINT rag_conversations_successful_answer CHECK (
                    success IS NOT TRUE
                    OR COALESCE(interaction_kind, 'chat_turn') <> 'chat_turn'
                    OR (document IS NOT NULL AND attribution IS NOT NULL)
                ) NOT VALID
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_attribution_evaluations (
                result_id TEXT PRIMARY KEY,
                graph_id TEXT NOT NULL,
                graph_hash TEXT NOT NULL,
                run_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                document_id TEXT NOT NULL,
                document_revision INTEGER NOT NULL,
                evaluator_version TEXT NOT NULL,
                checker_version TEXT,
                payload JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT rag_attribution_evaluations_payload_shape CHECK (
                    payload @> '{"schema_version": 1}'::jsonb
                    AND payload->>'result_id' = result_id
                    AND payload->>'graph_id' = graph_id
                    AND payload->>'graph_hash' = graph_hash
                    AND payload->>'run_id' = run_id
                    AND payload->>'session_id' = session_id
                    AND payload->>'document_id' = document_id
                )
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_attribution_evaluations
                DROP CONSTRAINT IF EXISTS
                    rag_attribution_evaluations_payload_shape,
                ADD CONSTRAINT rag_attribution_evaluations_payload_shape CHECK (
                    payload @> '{"schema_version": 1}'::jsonb
                    AND payload->>'result_id' = result_id
                    AND payload->>'graph_id' = graph_id
                    AND payload->>'graph_hash' = graph_hash
                    AND payload->>'run_id' = run_id
                    AND payload->>'session_id' = session_id
                    AND payload->>'document_id' = document_id
                )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_attribution_evaluations_run
            ON rag_attribution_evaluations (run_id, created_at DESC)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_attribution_evaluations_graph
            ON rag_attribution_evaluations (graph_hash, created_at DESC)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_attribution_evaluations_session
            ON rag_attribution_evaluations (session_id, created_at DESC)
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_tool_result_snapshots (
                snapshot_id TEXT PRIMARY KEY,
                interaction_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                call_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                ledger_id TEXT,
                arguments_hash TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                canonicalization_version TEXT NOT NULL,
                extractor_version TEXT NOT NULL,
                payload JSONB NOT NULL,
                captured_at TIMESTAMPTZ NOT NULL,
                CONSTRAINT rag_tool_result_snapshots_payload_shape CHECK (
                    payload @> '{"schema_version": 1}'::jsonb
                    AND payload->>'snapshot_id' = snapshot_id
                    AND payload->>'interaction_id' = interaction_id
                    AND payload->>'user_id' = user_id
                    AND payload->>'session_id' = session_id
                    AND payload->>'run_id' = run_id
                    AND payload->>'call_id' = call_id
                    AND payload->>'tool_name' = tool_name
                    AND payload->>'arguments_hash' = arguments_hash
                    AND payload->>'payload_hash' = payload_hash
                    AND payload->>'canonicalization_version' =
                        canonicalization_version
                    AND payload->>'extractor_version' = extractor_version
                ),
                CONSTRAINT rag_tool_result_snapshots_run_binding CHECK (
                    interaction_id = run_id
                ),
                CONSTRAINT rag_tool_result_snapshots_call_unique UNIQUE (
                    user_id, run_id, call_id
                )
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tool_result_snapshots_interaction
            ON rag_tool_result_snapshots (
                user_id, session_id, interaction_id, call_id
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_posthoc_verifications (
                verification_id TEXT PRIMARY KEY,
                interaction_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                graph_id TEXT NOT NULL,
                graph_hash TEXT NOT NULL,
                algorithm_version TEXT NOT NULL,
                input_digest TEXT NOT NULL,
                payload JSONB NOT NULL,
                verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT rag_posthoc_verifications_payload_shape CHECK (
                    payload @> '{"schema_version": 2}'::jsonb
                    AND payload->>'verification_id' = verification_id
                    AND payload->>'interaction_id' = interaction_id
                    AND payload->>'session_id' = session_id
                    AND payload->>'graph_id' = graph_id
                    AND payload->>'graph_hash' = graph_hash
                    AND payload->>'algorithm_version' = algorithm_version
                    AND payload->>'input_digest' = input_digest
                )
            )
        """)
        await conn.execute("""
            DELETE FROM rag_posthoc_verifications
            WHERE payload->>'schema_version' IS DISTINCT FROM '2'
        """)
        await conn.execute("""
            ALTER TABLE rag_posthoc_verifications
                DROP CONSTRAINT IF EXISTS
                    rag_posthoc_verifications_payload_shape,
                ADD CONSTRAINT rag_posthoc_verifications_payload_shape CHECK (
                    payload @> '{"schema_version": 2}'::jsonb
                    AND payload->>'verification_id' = verification_id
                    AND payload->>'interaction_id' = interaction_id
                    AND payload->>'session_id' = session_id
                    AND payload->>'graph_id' = graph_id
                    AND payload->>'graph_hash' = graph_hash
                    AND payload->>'algorithm_version' = algorithm_version
                    AND payload->>'input_digest' = input_digest
                )
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_posthoc_verifications_snapshot
            ON rag_posthoc_verifications (
                interaction_id, graph_hash, algorithm_version, input_digest
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_posthoc_verifications_latest
            ON rag_posthoc_verifications (interaction_id, verified_at DESC)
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
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_session_meta
            ADD COLUMN IF NOT EXISTS user_id TEXT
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
            CREATE INDEX IF NOT EXISTS idx_session_meta_global_search
            ON rag_session_meta USING gin (lower(title) gin_trgm_ops)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_session_meta_owner_pinned
            ON rag_session_meta (user_id, updated_at DESC)
            WHERE is_pinned = TRUE AND archived_at IS NULL
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_session_meta_automation_owner
            ON rag_session_meta (user_id, session_id)
            WHERE source_kind = 'automation' AND archived_at IS NULL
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
                PRIMARY KEY (user_id, session_id, call_id),
                CONSTRAINT rag_tool_continuations_loop_state_v13_live CHECK (
                    status NOT IN ('pending', 'resolved', 'claimed')
                    OR (
                        jsonb_typeof(snapshot->'loop_state') = 'object'
                        AND snapshot #> '{loop_state,schema_version}' = '13'::jsonb
                        AND jsonb_typeof(
                            snapshot #> '{loop_state,visible_evidence_ids}'
                        ) = 'array'
                        AND NOT (snapshot->'loop_state' ?| ARRAY[
                            'catalog_seen_evidence_ids',
                            'catalog_delivered_risk_evidence_ids',
                            'proposal_text_only_closeout',
                            'force_final_synthesis'
                        ])
                        AND NOT (
                            snapshot->'loop_state' ? 'emitted_source_urls'
                        )
                        AND NOT (
                            snapshot->'loop_state'
                            ? 'onboarding_text_only_closeout'
                        )
                    ) IS TRUE
                )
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
            CREATE TABLE IF NOT EXISTS rag_intent_checkpoints (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'claimed', 'completed', 'abandoned')),
                frontier_index BIGINT NOT NULL DEFAULT 0 CHECK (frontier_index >= 0),
                checkpoint JSONB NOT NULL,
                checkpoint_hash TEXT NOT NULL,
                version BIGINT NOT NULL DEFAULT 1 CHECK (version > 0),
                lease_id UUID,
                lease_expires_at TIMESTAMPTZ,
                cancel_requested_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id, run_id),
                CONSTRAINT rag_intent_checkpoints_loop_state_v13_live CHECK (
                    status NOT IN ('active', 'claimed')
                    OR (
                        (
                            frontier_index = 0
                            AND checkpoint->'phase' = '"admitted"'::jsonb
                            AND checkpoint->'frontier_index' = '0'::jsonb
                            AND (
                                NOT (checkpoint ? 'loop_state')
                                OR jsonb_typeof(
                                    checkpoint->'loop_state'
                                ) = 'null'
                            )
                        ) IS TRUE
                        OR (
                            jsonb_typeof(
                                checkpoint->'loop_state'
                            ) = 'object'
                            AND checkpoint #> '{loop_state,schema_version}'
                                = '13'::jsonb
                        AND jsonb_typeof(
                            checkpoint #> '{loop_state,visible_evidence_ids}'
                        ) = 'array'
                        AND NOT (checkpoint->'loop_state' ?| ARRAY[
                            'catalog_seen_evidence_ids',
                            'catalog_delivered_risk_evidence_ids',
                            'proposal_text_only_closeout',
                            'force_final_synthesis'
                        ])
                            AND NOT (
                                checkpoint->'loop_state'
                                ? 'emitted_source_urls'
                            )
                            AND NOT (
                                checkpoint->'loop_state'
                                ? 'onboarding_text_only_closeout'
                            )
                        ) IS TRUE
                    )
                )
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_intent_checkpoints
            ADD COLUMN IF NOT EXISTS checkpoint_hash TEXT
        """)
        await conn.execute("""
            ALTER TABLE rag_intent_checkpoints
            ADD COLUMN IF NOT EXISTS cancel_requested_at TIMESTAMPTZ
        """)
        await conn.execute("""
            UPDATE rag_intent_checkpoints
            SET status = CASE
                    WHEN status IN ('active', 'claimed') THEN 'abandoned'
                    ELSE status
                END,
                checkpoint = '{}'::jsonb,
                checkpoint_hash =
                    'sha256:44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a',
                lease_id = NULL,
                lease_expires_at = NULL,
                updated_at = NOW()
            WHERE checkpoint_hash IS NULL
        """)
        await conn.execute("""
            ALTER TABLE rag_intent_checkpoints
            ALTER COLUMN checkpoint_hash SET NOT NULL
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_intent_checkpoints_recoverable
            ON rag_intent_checkpoints (
                user_id, session_id, status, lease_expires_at, updated_at
            )
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_intent_checkpoints_one_active_session
            ON rag_intent_checkpoints (user_id, session_id)
            WHERE status IN ('active', 'claimed')
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_intent_tool_executions (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                call_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                provider_turn BIGINT NOT NULL CHECK (provider_turn >= 0),
                arguments_hash TEXT NOT NULL,
                read_only BOOLEAN NOT NULL,
                status TEXT NOT NULL DEFAULT 'executing'
                    CHECK (status IN ('executing', 'completed', 'uncertain')),
                lease_id UUID NOT NULL,
                output JSONB,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id, run_id, call_id),
                FOREIGN KEY (user_id, session_id, run_id)
                    REFERENCES rag_intent_checkpoints (user_id, session_id, run_id)
                    ON DELETE CASCADE
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_intent_tool_executions
            ADD COLUMN IF NOT EXISTS provider_turn BIGINT
        """)
        await conn.execute("""
            UPDATE rag_intent_tool_executions
            SET provider_turn = 0
            WHERE provider_turn IS NULL
        """)
        await conn.execute("""
            ALTER TABLE rag_intent_tool_executions
            ALTER COLUMN provider_turn SET NOT NULL
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_intent_tool_executions_status
            ON rag_intent_tool_executions (
                user_id, session_id, run_id, status
            )
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_intent_write_execution_once
            ON rag_intent_tool_executions (
                user_id, session_id, run_id, provider_turn,
                tool_name, arguments_hash
            )
            WHERE read_only = FALSE
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_intent_tool_execution_attempts (
                event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                attempt_id UUID NOT NULL,
                provider_call_id TEXT NOT NULL
                    CHECK (btrim(provider_call_id) <> ''),
                journal_call_id TEXT,
                related_attempt_id UUID,
                lease_id UUID NOT NULL,
                provider_turn BIGINT NOT NULL CHECK (provider_turn >= 0),
                tool_name TEXT NOT NULL CHECK (btrim(tool_name) <> ''),
                arguments_hash TEXT NOT NULL
                    CHECK (arguments_hash ~ '^sha256:[0-9a-f]{64}$'),
                semantic_key TEXT NOT NULL CHECK (btrim(semantic_key) <> ''),
                read_only BOOLEAN NOT NULL,
                stage TEXT NOT NULL CHECK (stage IN (
                    'logical_admitted', 'deduplicated', 'journal_claimed',
                    'replay', 'physical_started', 'physical_completed',
                    'physical_cancelled', 'physical_failed', 'uncertain'
                )),
                source_revision TEXT,
                outcome TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (user_id, session_id, run_id, attempt_id, stage),
                CHECK (
                    (stage = 'logical_admitted'
                        AND journal_call_id IS NULL
                        AND related_attempt_id IS NULL
                        AND source_revision IS NULL AND outcome IS NULL)
                    OR (stage = 'deduplicated'
                        AND journal_call_id IS NULL
                        AND related_attempt_id IS NOT NULL
                        AND source_revision IS NULL AND outcome IS NULL)
                    OR (stage IN (
                            'journal_claimed', 'replay',
                            'physical_started', 'uncertain'
                        )
                        AND journal_call_id IS NOT NULL
                        AND related_attempt_id IS NULL
                        AND source_revision IS NULL AND outcome IS NULL)
                    OR (stage = 'physical_completed'
                        AND journal_call_id IS NOT NULL
                        AND related_attempt_id IS NULL
                        AND outcome IS NOT NULL
                        AND outcome IN ('success', 'error'))
                    OR (stage = 'physical_cancelled'
                        AND journal_call_id IS NOT NULL
                        AND related_attempt_id IS NULL
                        AND source_revision IS NULL
                        AND outcome IS NOT NULL AND outcome = 'cancelled')
                    OR (stage = 'physical_failed'
                        AND journal_call_id IS NOT NULL
                        AND related_attempt_id IS NULL
                        AND source_revision IS NULL
                        AND outcome IS NOT NULL AND btrim(outcome) <> '')
                )
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_intent_tool_attempts_run_time
            ON rag_intent_tool_execution_attempts (
                user_id, session_id, run_id, created_at, event_id
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_intent_tool_attempts_semantic_stage
            ON rag_intent_tool_execution_attempts (
                user_id, run_id, semantic_key, stage
            )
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

        await conn.execute(_PGCRYPTO_SQL)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_dream_profile_blocks (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                current_revision_id UUID,
                current_revision_no BIGINT,
                content_markdown TEXT NOT NULL DEFAULT '',
                source TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_dream_profile_global_search
            ON rag_dream_profile_blocks USING gin (
                lower(title || ' ' || content_markdown) gin_trgm_ops
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_dream_profile_revisions (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id TEXT NOT NULL,
                revision_no BIGINT,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                title_before TEXT,
                base_revision_id UUID,
                content_before TEXT NOT NULL DEFAULT '',
                content_after TEXT NOT NULL DEFAULT '',
                evaluation_id UUID,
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
                DROP COLUMN IF EXISTS sections,
                ADD COLUMN IF NOT EXISTS current_revision_no BIGINT;
            ALTER TABLE rag_dream_profile_revisions
                DROP COLUMN IF EXISTS sections_before,
                DROP COLUMN IF EXISTS sections_after,
                DROP COLUMN IF EXISTS patches,
                ADD COLUMN IF NOT EXISTS revision_no BIGINT,
                ADD COLUMN IF NOT EXISTS title_before TEXT,
                ADD COLUMN IF NOT EXISTS evaluation_id UUID;
        """)
        await conn.execute("""
            WITH ranked AS (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY user_id ORDER BY created_at, id
                       ) AS revision_no
                FROM rag_dream_profile_revisions
            )
            UPDATE rag_dream_profile_revisions AS revision
            SET revision_no = ranked.revision_no
            FROM ranked
            WHERE revision.id = ranked.id
              AND revision.revision_no IS NULL
        """)
        await conn.execute("""
            UPDATE rag_dream_profile_revisions AS revision
            SET title_before = COALESCE(base.title, 'Dream financial profile')
            FROM rag_dream_profile_revisions AS candidate
            LEFT JOIN rag_dream_profile_revisions AS base
              ON base.user_id = candidate.user_id
             AND base.id = candidate.base_revision_id
            WHERE revision.id = candidate.id
              AND revision.title_before IS NULL
        """)
        await conn.execute("""
            UPDATE rag_dream_profile_blocks AS block
            SET current_revision_no = revision.revision_no
            FROM rag_dream_profile_revisions AS revision
            WHERE revision.user_id = block.user_id
              AND revision.id = block.current_revision_id
              AND block.current_revision_no IS NULL
        """)
        await conn.execute("""
            ALTER TABLE rag_dream_profile_revisions
                ALTER COLUMN revision_no SET NOT NULL,
                ALTER COLUMN title_before SET NOT NULL
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_dream_profile_revisions_owner_id
            ON rag_dream_profile_revisions (user_id, id)
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_dream_profile_revisions_owner_no
            ON rag_dream_profile_revisions (user_id, revision_no)
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_dream_consolidation_snapshots (
                user_id TEXT NOT NULL,
                snapshot_id TEXT NOT NULL,
                base_revision_id UUID,
                payload JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '30 days'),
                PRIMARY KEY (user_id, snapshot_id),
                CHECK (snapshot_id ~ '^[a-f0-9]{64}$'),
                CHECK (jsonb_typeof(payload) = 'object'),
                CONSTRAINT dream_consolidation_snapshots_base_revision_fkey
                    FOREIGN KEY (user_id, base_revision_id)
                    REFERENCES rag_dream_profile_revisions (user_id, id)
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_dream_consolidation_snapshots
            ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ
                NOT NULL DEFAULT (NOW() + INTERVAL '30 days')
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_dream_snapshots_owner_expires
            ON rag_dream_consolidation_snapshots (user_id, expires_at)
        """)
        await conn.execute("""
            CREATE OR REPLACE FUNCTION prevent_dream_snapshot_update()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION 'Dream consolidation snapshots are immutable';
            END
            $$;

            DROP TRIGGER IF EXISTS trg_dream_snapshot_immutable
            ON rag_dream_consolidation_snapshots;
            CREATE TRIGGER trg_dream_snapshot_immutable
            BEFORE UPDATE ON rag_dream_consolidation_snapshots
            FOR EACH ROW EXECUTE FUNCTION prevent_dream_snapshot_update();
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_dream_profile_evaluations (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id TEXT NOT NULL,
                base_revision_id UUID,
                base_revision_no BIGINT NOT NULL CHECK (base_revision_no >= 0),
                decision TEXT NOT NULL CHECK (
                    decision IN ('update', 'no_change', 'blocked')
                ),
                status TEXT NOT NULL CHECK (
                    status IN ('planned', 'recorded', 'committed')
                ),
                candidate_title TEXT,
                candidate_content_markdown TEXT,
                evaluated_claims JSONB NOT NULL DEFAULT '[]'::jsonb,
                conflicts JSONB NOT NULL DEFAULT '[]'::jsonb,
                stale_claims JSONB NOT NULL DEFAULT '[]'::jsonb,
                evidence_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
                context_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
                snapshot_id TEXT,
                change_set_hash TEXT,
                operations JSONB NOT NULL DEFAULT '[]'::jsonb,
                automation_id TEXT,
                automation_run_id TEXT,
                automation_attempt_id TEXT,
                committed_revision_id UUID,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                committed_at TIMESTAMPTZ,
                CHECK (jsonb_typeof(evaluated_claims) = 'array'),
                CHECK (jsonb_typeof(conflicts) = 'array'),
                CHECK (jsonb_typeof(stale_claims) = 'array'),
                CHECK (jsonb_typeof(evidence_refs) = 'array'),
                CHECK (jsonb_typeof(context_snapshot) = 'object'),
                CONSTRAINT dream_profile_evaluations_operations_array
                    CHECK (jsonb_typeof(operations) = 'array'),
                CHECK (
                    (decision = 'update' AND candidate_title IS NOT NULL
                        AND candidate_content_markdown IS NOT NULL)
                    OR decision IN ('no_change', 'blocked')
                ),
                CONSTRAINT dream_profile_evaluations_base_revision_fkey
                    FOREIGN KEY (user_id, base_revision_id)
                    REFERENCES rag_dream_profile_revisions (user_id, id)
            )
        """)
        await conn.execute("""
            ALTER TABLE rag_dream_profile_evaluations
                ADD COLUMN IF NOT EXISTS snapshot_id TEXT,
                ADD COLUMN IF NOT EXISTS change_set_hash TEXT,
                ADD COLUMN IF NOT EXISTS operations JSONB NOT NULL DEFAULT '[]'::jsonb
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_dream_profile_evaluations_owner_id
            ON rag_dream_profile_evaluations (user_id, id)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_dream_profile_evaluations_owner_created
            ON rag_dream_profile_evaluations (user_id, created_at DESC)
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_dream_profile_evaluations_change_set
            ON rag_dream_profile_evaluations (user_id, change_set_hash)
            WHERE change_set_hash IS NOT NULL
        """)
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'dream_profile_evaluations_operations_array'
                ) THEN
                    ALTER TABLE rag_dream_profile_evaluations
                    ADD CONSTRAINT dream_profile_evaluations_operations_array
                    CHECK (jsonb_typeof(operations) = 'array');
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'dream_profile_evaluations_snapshot_fkey'
                ) THEN
                    ALTER TABLE rag_dream_profile_evaluations
                    ADD CONSTRAINT dream_profile_evaluations_snapshot_fkey
                    FOREIGN KEY (user_id, snapshot_id)
                    REFERENCES rag_dream_consolidation_snapshots (user_id, snapshot_id)
                    NOT VALID;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'dream_profile_blocks_current_revision_fkey'
                ) THEN
                    ALTER TABLE rag_dream_profile_blocks
                    ADD CONSTRAINT dream_profile_blocks_current_revision_fkey
                    FOREIGN KEY (user_id, current_revision_id)
                    REFERENCES rag_dream_profile_revisions (user_id, id);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'dream_profile_revisions_base_revision_fkey'
                ) THEN
                    ALTER TABLE rag_dream_profile_revisions
                    ADD CONSTRAINT dream_profile_revisions_base_revision_fkey
                    FOREIGN KEY (user_id, base_revision_id)
                    REFERENCES rag_dream_profile_revisions (user_id, id);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'dream_profile_revisions_evaluation_fkey'
                ) THEN
                    ALTER TABLE rag_dream_profile_revisions
                    ADD CONSTRAINT dream_profile_revisions_evaluation_fkey
                    FOREIGN KEY (user_id, evaluation_id)
                    REFERENCES rag_dream_profile_evaluations (user_id, id);
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'dream_profile_evaluations_committed_revision_fkey'
                ) THEN
                    ALTER TABLE rag_dream_profile_evaluations
                    ADD CONSTRAINT dream_profile_evaluations_committed_revision_fkey
                    FOREIGN KEY (user_id, committed_revision_id)
                    REFERENCES rag_dream_profile_revisions (user_id, id);
                END IF;
            END
            $$
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS rag_dream_profile_read_cursors (
                user_id TEXT PRIMARY KEY,
                last_seen_revision_id UUID NOT NULL,
                last_seen_revision_no BIGINT NOT NULL CHECK (last_seen_revision_no > 0),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT dream_profile_read_cursors_revision_fkey
                    FOREIGN KEY (user_id, last_seen_revision_id)
                    REFERENCES rag_dream_profile_revisions (user_id, id)
                    ON DELETE CASCADE
            )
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
        legacy_fork_schema = bool(
            await conn.fetchval(
                """
                SELECT to_regclass('chat_thread_turn_refs') IS NOT NULL
                    OR EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_schema = current_schema()
                          AND table_name = 'chat_thread_forks'
                          AND column_name = 'session_id'
                    )
                """
            )
        )
        if legacy_fork_schema:
            # These tables are derived from the durable rollout. Recreate the
            # final cursor shape before the one-time hard cut projects it.
            await conn.execute("DROP TABLE IF EXISTS chat_protocol_thread_state")
            await conn.execute("DROP TABLE IF EXISTS chat_protocol_records")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_turns (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                ordinal BIGINT NOT NULL CHECK (ordinal >= 0),
                kind TEXT NOT NULL CHECK (
                    kind IN ('regular', 'automation')
                ),
                status TEXT NOT NULL CHECK (
                    status IN ('inProgress', 'completed', 'interrupted', 'failed')
                ),
                client_user_message_id TEXT,
                error JSONB,
                interrupt_requested_at TIMESTAMPTZ,
                started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                completed_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id, turn_id),
                CHECK ((status = 'failed') = (error IS NOT NULL)),
                CHECK ((status = 'inProgress') = (completed_at IS NULL))
            )
        """)
        await conn.execute("""
            ALTER TABLE chat_turns
            ADD COLUMN IF NOT EXISTS ordinal BIGINT
        """)
        await conn.execute("""
            WITH ranked AS (
                SELECT user_id, session_id, turn_id,
                       row_number() OVER (
                           PARTITION BY user_id, session_id
                           ORDER BY started_at, turn_id
                       ) - 1 AS ordinal
                FROM chat_turns
            )
            UPDATE chat_turns AS turn
            SET ordinal = ranked.ordinal
            FROM ranked
            WHERE turn.user_id = ranked.user_id
              AND turn.session_id = ranked.session_id
              AND turn.turn_id = ranked.turn_id
              AND turn.ordinal IS NULL
        """)
        await conn.execute("""
            ALTER TABLE chat_turns
            ALTER COLUMN ordinal SET NOT NULL
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_turn_inputs (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                ordinal BIGINT NOT NULL CHECK (ordinal >= 0),
                client_user_message_id TEXT,
                input JSONB NOT NULL CHECK (jsonb_typeof(input) = 'array'),
                state TEXT NOT NULL CHECK (
                    state IN ('pending', 'committed', 'cancelled')
                ),
                accepted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                committed_at TIMESTAMPTZ,
                PRIMARY KEY (user_id, session_id, turn_id, ordinal),
                FOREIGN KEY (user_id, session_id, turn_id)
                    REFERENCES chat_turns (user_id, session_id, turn_id)
                    ON DELETE CASCADE,
                CHECK ((state = 'committed') = (committed_at IS NOT NULL))
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_session_turn_state (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                active_turn_id TEXT,
                interrupt_requested_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id),
                FOREIGN KEY (user_id, session_id, active_turn_id)
                    REFERENCES chat_turns (user_id, session_id, turn_id)
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_thread_forks (
                user_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                forked_from_id TEXT NOT NULL,
                last_turn_id TEXT,
                before_turn_id TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, thread_id),
                CHECK (last_turn_id IS NULL OR before_turn_id IS NULL)
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_thread_metadata (
                user_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                metadata JSONB NOT NULL CHECK (jsonb_typeof(metadata) = 'object'),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, thread_id)
            )
        """)
        if legacy_fork_schema:
            await conn.execute("""
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_schema = current_schema()
                          AND table_name = 'chat_thread_forks'
                          AND column_name = 'metadata'
                    ) THEN
                        EXECUTE $copy$
                            INSERT INTO chat_thread_metadata (
                                user_id, thread_id, metadata
                            )
                            SELECT user_id, thread_id, metadata
                            FROM chat_thread_forks
                            WHERE metadata IS NOT NULL
                            ON CONFLICT (user_id, thread_id) DO UPDATE
                            SET metadata = EXCLUDED.metadata,
                                updated_at = NOW()
                        $copy$;
                    END IF;
                END
                $$
            """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_protocol_records (
                user_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                sequence BIGINT NOT NULL CHECK (sequence >= 1),
                source_key TEXT NOT NULL CHECK (source_key <> ''),
                source_sequence BIGINT NOT NULL CHECK (source_sequence >= 0),
                record_kind TEXT NOT NULL CHECK (record_kind IN (
                    'turn_started', 'turn_completed',
                    'item_started', 'item_delta', 'item_completed',
                    'error', 'sidecar', 'context_marker'
                )),
                payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
                context_only BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, thread_id, sequence),
                UNIQUE (user_id, thread_id, source_key, source_sequence),
                FOREIGN KEY (user_id, thread_id, turn_id)
                    REFERENCES chat_turns (user_id, session_id, turn_id)
                    ON DELETE CASCADE,
                CHECK ((record_kind = 'context_marker') = context_only)
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_protocol_thread_state (
                user_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                next_sequence BIGINT NOT NULL CHECK (next_sequence >= 1),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, thread_id)
            )
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_turns_one_active_thread
            ON chat_turns (user_id, session_id)
            WHERE status = 'inProgress'
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_turns_thread_started
            ON chat_turns (user_id, session_id, ordinal)
        """)
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_turns_thread_ordinal
            ON chat_turns (user_id, session_id, ordinal)
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_turn_inputs_pending
            ON chat_turn_inputs (user_id, session_id, turn_id, ordinal)
            WHERE state = 'pending'
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_protocol_records_turn_sequence
            ON chat_protocol_records (user_id, thread_id, turn_id, sequence)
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

        # Post-terminal job accounting is a separate runtime contract, but its
        # terminal foreign key depends on the event log created immediately
        # above. Cloud deployments install the same schema via migration.
        from vestry.runtime.accounting_barrier import (
            ensure_accounting_barrier_schema,
        )

        await ensure_accounting_barrier_schema(conn)
        self._accounting_barrier_schema_ensured = True

        # A read state is a per-user consumer cursor over the canonical chat
        # protocol. Keep it separate from rag_session_meta so lifecycle/title
        # writes cannot accidentally advance what the user has actually seen.
        await conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_session_meta_owner_session_unique
            ON rag_session_meta (user_id, session_id)
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_session_read_state (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                last_read_global_seq BIGINT NOT NULL DEFAULT 0
                    CHECK (last_read_global_seq >= 0),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id),
                CONSTRAINT chat_session_read_state_owner_session_fkey
                    FOREIGN KEY (user_id, session_id)
                    REFERENCES rag_session_meta (user_id, session_id)
                    ON DELETE CASCADE
            )
        """)
        legacy_read_state_exists = await conn.fetchval(
            "SELECT to_regclass('chat_session_read_cursors') IS NOT NULL"
        )
        if legacy_read_state_exists:
            # Preserve the prior read/unread truth while translating the cursor
            # from the retired runtime-event domain into canonical sequence.
            await conn.execute(
                """
                WITH legacy_attention AS (
                    SELECT event.session_id, event.user_id,
                           MAX(event.global_seq) AS sequence
                    FROM chat_run_events AS event
                    WHERE event.item_kind = 'emitted_event'
                      AND event.event->>'event' = ANY($1::text[])
                    GROUP BY event.session_id, event.user_id
                ),
                canonical_attention AS (
                    SELECT record.thread_id AS session_id, record.user_id,
                           MAX(record.sequence) AS sequence
                    FROM chat_protocol_records AS record
                    WHERE (
                        record.record_kind = 'turn_completed'
                        AND record.payload #>> '{turn,status}' = ANY($2::text[])
                      ) OR (
                        record.record_kind = 'sidecar'
                        AND record.payload->>'method' = ANY($3::text[])
                      )
                    GROUP BY record.thread_id, record.user_id
                )
                INSERT INTO chat_session_read_state (
                    user_id, session_id, last_read_global_seq, updated_at
                )
                SELECT legacy.user_id, legacy.session_id,
                       CASE
                         WHEN legacy.last_read_global_seq >= COALESCE(old.sequence, 0)
                         THEN COALESCE(canonical.sequence, 0)
                         ELSE 0
                       END,
                       legacy.updated_at
                FROM chat_session_read_cursors AS legacy
                LEFT JOIN legacy_attention AS old
                  ON old.session_id = legacy.session_id
                 AND old.user_id = legacy.user_id
                LEFT JOIN canonical_attention AS canonical
                  ON canonical.session_id = legacy.session_id
                 AND canonical.user_id = legacy.user_id
                ON CONFLICT (user_id, session_id) DO NOTHING
                """,
                [
                    "run_completed",
                    "run_failed",
                    "run_interrupted",
                    "tool_permission_request",
                ],
                list(ATTENTION_TURN_STATUSES),
                list(ATTENTION_SIDECAR_METHODS),
            )
            await conn.execute("DROP TABLE chat_session_read_cursors")
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_constraint
                    WHERE conname = 'chat_session_read_state_owner_session_fkey'
                      AND conrelid = 'chat_session_read_state'::regclass
                ) THEN
                    ALTER TABLE chat_session_read_state
                    ADD CONSTRAINT chat_session_read_state_owner_session_fkey
                    FOREIGN KEY (user_id, session_id)
                    REFERENCES rag_session_meta (user_id, session_id)
                    ON DELETE CASCADE;
                END IF;
            END
            $$
        """)
        # Existing sessions without read state begin at their current canonical
        # attention cursor. register_session creates a zero cursor for new work.
        await conn.execute("""
            INSERT INTO chat_session_read_state (
                user_id, session_id, last_read_global_seq, updated_at
            )
            SELECT
                meta.user_id,
                meta.session_id,
                COALESCE(
                    MAX(record.sequence) FILTER (
                        WHERE (
                            record.record_kind = 'turn_completed'
                            AND record.payload #>> '{turn,status}' = ANY($1::text[])
                          ) OR (
                            record.record_kind = 'sidecar'
                            AND record.payload->>'method' = ANY($2::text[])
                          )
                    ),
                    0
                ),
                NOW()
            FROM rag_session_meta AS meta
            LEFT JOIN chat_protocol_records AS record
              ON record.thread_id = meta.session_id
             AND record.user_id = meta.user_id
            WHERE meta.user_id IS NOT NULL
            GROUP BY meta.user_id, meta.session_id
            ON CONFLICT (user_id, session_id) DO NOTHING
        """, list(ATTENTION_TURN_STATUSES), list(ATTENTION_SIDECAR_METHODS))

        # Local/desktop MemoryService startup owns the dynamic memory schema.
        # Cloud/Supabase deployments disable this path and use the checked-in
        # migration instead, keeping both installation modes aligned.
        from vestry.automation.schema import ensure_automation_schema
        from vestry.mission.schema import ensure_financial_mission_schema

        memory_table_schema = await conn.fetchval("SELECT current_schema()")
        if not isinstance(memory_table_schema, str) or not memory_table_schema:
            raise RuntimeError(
                "PostgreSQL did not report an active memory table schema"
            )
        await ensure_automation_schema(
            conn,
            memory_table_schema=memory_table_schema,
        )
        await ensure_financial_mission_schema(conn)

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
                answer_plain_text TEXT,
                thinking_steps JSONB,
                thinking_start_ms BIGINT,
                interaction_kind TEXT,
                interaction_metadata JSONB,
                tool_permissions JSONB,
                document JSONB,
                attribution JSONB,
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
            ADD COLUMN IF NOT EXISTS document JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
            ADD COLUMN IF NOT EXISTS attribution JSONB
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
                DROP CONSTRAINT IF EXISTS rag_memory_short_attribution_pair,
                DROP CONSTRAINT IF EXISTS rag_memory_short_successful_answer
        """)
        await conn.execute("""
            ALTER TABLE rag_memory_short
                ADD CONSTRAINT rag_memory_short_attribution_pair CHECK (
                    (document IS NULL) = (attribution IS NULL)
                    AND (
                        document IS NULL
                        OR (
                            document @> '{"schema_version": 2}'::jsonb
                            AND attribution @> '{"schema_version": 2}'::jsonb
                            AND document->>'document_id' = attribution->>'document_id'
                            AND document->>'revision' = attribution->>'revision'
                        )
                    )
                ) NOT VALID,
                ADD CONSTRAINT rag_memory_short_successful_answer CHECK (
                    success IS NOT TRUE
                    OR COALESCE(interaction_kind, 'chat_turn') <> 'chat_turn'
                    OR (document IS NOT NULL AND attribution IS NOT NULL)
                ) NOT VALID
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
        await conn.execute(_PGCRYPTO_SQL)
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
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_curated_global_search
            ON rag_memory_curated USING gin (
                lower(title || ' ' || body) gin_trgm_ops
            )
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

    async def _ready_pool(self) -> asyncpg.Pool:
        """Return the initialized pool shared by tenant and infrastructure work."""
        await self._ensure_pool()
        if not self._table_ensured or (
            self._use_tiered and not self._tiered_tables_ensured
        ):
            async with self._schema_bootstrap_lock:
                if not self._schema_bootstrap_enabled:
                    self._table_ensured = True
                    self._tiered_tables_ensured = True
                else:
                    if not self._table_ensured:
                        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
                            await self._create_table_if_needed(conn)
                        self._table_ensured = True
                    if self._use_tiered and not self._tiered_tables_ensured:
                        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
                            await self._create_tiered_tables_if_needed(conn)
                        self._tiered_tables_ensured = True
        if self._pool is None:  # pragma: no cover - guarded by _ensure_pool
            raise RuntimeError("memory connection pool is unavailable")
        return self._pool

    @asynccontextmanager
    async def _connection(self) -> AsyncGenerator[asyncpg.Connection, None]:
        """Acquire a request connection with the active tenant scope."""
        pool = await self._ready_pool()
        async with pool.acquire() as conn:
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

    @asynccontextmanager
    async def _transaction_connection(
        self,
        *,
        isolation: str | None = None,
    ) -> AsyncGenerator[asyncpg.Connection, None]:
        """Own one tenant-scoped transaction at the requested isolation."""

        pool = await self._ready_pool()
        async with pool.acquire() as conn, conn.transaction(isolation=isolation):
            owner_user_id = get_ledger_owner_user_id()
            if owner_user_id:
                await conn.execute(
                    "SELECT set_config('app.current_user_id', $1, true)",
                    owner_user_id,
                )
            yield conn

    @asynccontextmanager
    async def notification_connection(
        self,
    ) -> AsyncGenerator[asyncpg.Connection, None]:
        """Acquire a dedicated session connection for PostgreSQL LISTEN.

        Transaction-mode poolers cannot preserve LISTEN session state, so cloud
        deployments must configure ``RAG_DB_NOTIFICATION_DSN`` to a direct or
        session-pooler endpoint.
        """
        if not self._notification_dsn:
            raise RuntimeError(
                "RAG_DB_NOTIFICATION_DSN is required for PostgreSQL notifications "
                "when RAG_DB_MODE=cloud"
            )
        connection = await asyncpg.connect(
            self._notification_dsn,
            statement_cache_size=0,
        )
        try:
            yield connection
        finally:
            await connection.close()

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
    def _attributed_answer_from_jsonb(
        *,
        document_value: Any,
        attribution_value: Any,
    ) -> AttributedAnswer | None:
        raw_document = MemoryService._parse_jsonb(document_value)
        raw_attribution = MemoryService._parse_jsonb(attribution_value)
        if raw_document is None and raw_attribution is None:
            return None
        if raw_document is None or raw_attribution is None:
            raise ValueError(
                "Persisted document and attribution must be present together"
            )
        return AttributedAnswer(
            document=AnswerDocument.model_validate_json(
                json.dumps(raw_document, ensure_ascii=False)
            ),
            attribution=AttributionGraphSnapshot.model_validate_json(
                json.dumps(raw_attribution, ensure_ascii=False)
            ),
        )

    def _interaction_from_rag_conversation_row(
        self,
        row: Any,
        *,
        similarity: float | None = None,
    ) -> Interaction:
        """Build Interaction from a rag_conversations row (shared read shape)."""
        thinking_steps = self._parse_jsonb(row["thinking_steps"])
        tool_permissions = self._parse_jsonb(row.get("tool_permissions"))
        interaction_metadata = self._parse_jsonb(row.get("interaction_metadata"))
        answer = self._attributed_answer_from_jsonb(
            document_value=row.get("document"),
            attribution_value=row.get("attribution"),
        )
        return Interaction(
            interaction_id=row["id"],
            session_id=row["session_id"],
            query=row["query"],
            response_summary=row["response_summary"],
            tools_used=row["tools_used"] or [],
            output_schema=row["output_schema"],
            thinking_steps=thinking_steps,
            thinking_start_ms=row.get("thinking_start_ms"),
            reasoning_text=row.get("reasoning_text"),
            interaction_kind=row.get("interaction_kind"),
            interaction_metadata=interaction_metadata,
            tool_permissions=tool_permissions,
            document=answer.document if answer is not None else None,
            attribution=answer.attribution if answer is not None else None,
            success=row["success"],
            feedback_vote=row.get("feedback_vote"),
            created_at=row["created_at"],
            similarity=similarity,
        )

    async def _generate_embedding(
        self,
        text: str,
        *,
        input_type: Literal["query", "document"],
        user_id: str | None,
    ) -> str | None:
        """Generate embedding string for a text, or None if no embedder."""
        if not self._embedder:
            return None
        embedding = (
            await self._embedder.embed(
                [text],
                input_type=input_type,
                user_id=user_id,
            )
        ).embeddings[0]
        return f"[{','.join(str(x) for x in embedding)}]"

    @staticmethod
    def _tool_result_snapshot_from_row(
        row: Mapping[str, Any],
    ) -> ToolResultSnapshot:
        from vestry.attribution.source_snapshot import ToolResultSnapshot

        payload = MemoryService._parse_jsonb(row["payload"])
        if not isinstance(payload, dict):
            raise ValueError("Persisted tool result snapshot payload is invalid")
        return ToolResultSnapshot.model_validate_json(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )

    async def save_tool_result_snapshot(
        self,
        snapshot: ToolResultSnapshot,
    ) -> ToolResultSnapshot:
        """Persist one immutable provider-call proof with retry idempotency."""

        payload = snapshot.model_dump(mode="json")
        async with self._connection() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO rag_tool_result_snapshots (
                    snapshot_id, interaction_id, user_id, session_id, run_id,
                    call_id, tool_name, ledger_id, arguments_hash, payload_hash,
                    canonicalization_version, extractor_version, payload,
                    captured_at
                )
                VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12,
                    $13::jsonb, $14
                )
                ON CONFLICT (user_id, run_id, call_id) DO NOTHING
                """,
                snapshot.snapshot_id,
                snapshot.interaction_id,
                snapshot.user_id,
                snapshot.session_id,
                snapshot.run_id,
                snapshot.call_id,
                snapshot.tool_name,
                snapshot.ledger_id,
                snapshot.arguments_hash,
                snapshot.payload_hash,
                snapshot.canonicalization_version,
                snapshot.extractor_version,
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                snapshot.captured_at,
            )
            row = await conn.fetchrow(
                """
                SELECT payload
                FROM rag_tool_result_snapshots
                WHERE user_id = $1 AND run_id = $2 AND call_id = $3
                """,
                snapshot.user_id,
                snapshot.run_id,
                snapshot.call_id,
            )
        if row is None:
            raise RuntimeError("Tool result snapshot was not persisted")
        persisted = self._tool_result_snapshot_from_row(row)
        persisted_proof = persisted.model_dump(exclude={"captured_at"})
        requested_proof = snapshot.model_dump(exclude={"captured_at"})
        if persisted_proof != requested_proof:
            raise ValueError(
                "Tool call identity was reused with a different result snapshot"
            )
        return persisted

    async def get_tool_result_snapshots_for_proofs(
        self,
        *,
        session_id: str,
        proof_refs: tuple[ToolResultProofRef, ...],
        user_id: str | None = None,
    ) -> tuple[ToolResultSnapshot, ...]:
        """Load an exact generation-proof closure after ownership validation."""

        if not proof_refs:
            return ()
        ordered_refs = tuple(
            sorted(
                set(proof_refs),
                key=lambda ref: (ref.run_id, ref.call_id),
            )
        )
        run_ids = [ref.run_id for ref in ordered_refs]
        call_ids = [ref.call_id for ref in ordered_refs]
        owner = user_id or self._default_user_id
        async with self._connection() as conn:
            rows = await conn.fetch(
                """
                WITH requested_proofs(run_id, call_id) AS (
                    SELECT *
                    FROM unnest($1::text[], $2::text[])
                )
                SELECT snapshot.payload
                FROM rag_tool_result_snapshots AS snapshot
                JOIN requested_proofs AS requested
                  ON requested.run_id = snapshot.run_id
                 AND requested.call_id = snapshot.call_id
                JOIN rag_conversations AS origin
                  ON origin.id = snapshot.interaction_id
                 AND origin.session_id = snapshot.session_id
                 AND origin.user_id = snapshot.user_id
                WHERE snapshot.session_id = $3
                  AND snapshot.user_id = $4
                ORDER BY snapshot.run_id, snapshot.call_id, snapshot.snapshot_id
                """,
                run_ids,
                call_ids,
                session_id,
                owner,
            )
        return tuple(self._tool_result_snapshot_from_row(row) for row in rows)

    @staticmethod
    def _posthoc_verification_record_from_row(
        row: Mapping[str, Any],
    ) -> PostHocVerificationRecord:
        from vestry.attribution.posthoc_verification import (
            PostHocVerificationRecord,
            PostHocVerificationResult,
        )

        payload = MemoryService._parse_jsonb(row["payload"])
        if not isinstance(payload, dict):
            raise ValueError("Persisted post-hoc verification payload is invalid")
        verified_at = row["verified_at"]
        if not isinstance(verified_at, datetime):
            raise ValueError("Persisted post-hoc verification timestamp is invalid")
        return PostHocVerificationRecord(
            # JSONB arrays are returned as Python lists. Attribution models are
            # strict and deliberately use tuples for immutable collections, so
            # validating the already-decoded mapping rejects otherwise-valid
            # persisted JSON. Re-enter through Pydantic's JSON boundary, where
            # JSON arrays are canonically restored to tuples.
            result=PostHocVerificationResult.model_validate_json(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            ),
            verified_at=verified_at,
        )

    async def save_posthoc_verification(
        self,
        result: PostHocVerificationResult,
        *,
        user_id: str | None = None,
    ) -> PostHocVerificationRecord:
        """Persist one idempotent snapshot verification without rewriting its graph."""

        owner = user_id or self._default_user_id
        payload = result.model_dump(mode="json")
        async with self._connection() as conn, conn.transaction():
            graph_hash = await conn.fetchval(
                """
                SELECT attribution->>'graph_hash'
                FROM rag_conversations
                WHERE id = $1 AND session_id = $2 AND user_id = $3
                """,
                result.interaction_id,
                result.session_id,
                owner,
            )
            if graph_hash is None:
                raise KeyError(result.interaction_id)
            if graph_hash != result.graph_hash:
                raise ValueError(
                    "Verification graph does not match persisted interaction"
                )
            await conn.execute(
                """
                INSERT INTO rag_posthoc_verifications (
                    verification_id, interaction_id, user_id, session_id,
                    graph_id, graph_hash, algorithm_version, input_digest, payload
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb)
                ON CONFLICT (verification_id) DO NOTHING
                """,
                result.verification_id,
                result.interaction_id,
                owner,
                result.session_id,
                result.graph_id,
                result.graph_hash,
                result.algorithm_version,
                result.input_digest,
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            )
            row = await conn.fetchrow(
                """
                SELECT payload, verified_at
                FROM rag_posthoc_verifications
                WHERE verification_id = $1 AND user_id = $2
                """,
                result.verification_id,
                owner,
            )
        if row is None:
            raise RuntimeError("Post-hoc verification was not persisted")
        record = self._posthoc_verification_record_from_row(row)
        if record.result != result:
            raise ValueError(
                "Verification identity was reused with a different result"
            )
        return record

    async def get_posthoc_verification(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str | None = None,
        algorithm_version: str | None = None,
    ) -> PostHocVerificationRecord | None:
        """Return the newest compatible verification owned by the caller."""

        owner = user_id or self._default_user_id
        async with self._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT verification.payload, verification.verified_at
                FROM rag_posthoc_verifications AS verification
                JOIN rag_conversations AS interaction
                  ON interaction.id = verification.interaction_id
                 AND interaction.session_id = verification.session_id
                WHERE verification.interaction_id = $1
                  AND verification.session_id = $2
                  AND verification.user_id = $3
                  AND interaction.user_id = $3
                  AND verification.graph_hash = interaction.attribution->>'graph_hash'
                  AND ($4::text IS NULL OR verification.algorithm_version = $4)
                ORDER BY
                    verification.verified_at DESC,
                    verification.verification_id DESC
                LIMIT 1
                """,
                interaction_id,
                session_id,
                owner,
                algorithm_version,
            )
        if row is None:
            return None
        return self._posthoc_verification_record_from_row(row)

    async def get_posthoc_verifications(
        self,
        *,
        session_id: str,
        interaction_ids: list[str],
        user_id: str | None = None,
        algorithm_version: str | None = None,
    ) -> dict[str, PostHocVerificationRecord]:
        """Batch-load the newest compatible verification for history turns."""

        if not interaction_ids:
            return {}
        owner = user_id or self._default_user_id
        async with self._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT ON (verification.interaction_id)
                    verification.interaction_id,
                    verification.payload,
                    verification.verified_at
                FROM rag_posthoc_verifications AS verification
                JOIN rag_conversations AS interaction
                  ON interaction.id = verification.interaction_id
                 AND interaction.session_id = verification.session_id
                WHERE verification.session_id = $1
                  AND verification.interaction_id = ANY($2::text[])
                  AND verification.user_id = $3
                  AND interaction.user_id = $3
                  AND verification.graph_hash = interaction.attribution->>'graph_hash'
                  AND ($4::text IS NULL OR verification.algorithm_version = $4)
                ORDER BY
                    verification.interaction_id,
                    verification.verified_at DESC,
                    verification.verification_id DESC
                """,
                session_id,
                interaction_ids,
                owner,
                algorithm_version,
            )
        return {
            str(row["interaction_id"]): self._posthoc_verification_record_from_row(
                row
            )
            for row in rows
        }

    async def save_attribution_evaluation(
        self,
        result: ShadowEvaluationResult,
    ) -> None:
        """Persist one immutable shadow result without touching the answer graph."""

        payload = result.model_dump(mode="json")
        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_attribution_evaluations (
                    result_id, graph_id, graph_hash, run_id, session_id,
                    document_id, document_revision, evaluator_version,
                    checker_version, payload
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb)
                ON CONFLICT (result_id) DO NOTHING
                """,
                result.result_id,
                result.graph_id,
                result.graph_hash,
                result.run_id,
                result.session_id,
                result.document_id,
                result.document_revision,
                result.evaluator_version,
                result.checker_version,
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            )

    @staticmethod
    def _attribution_evaluation_record_from_row(
        row: Mapping[str, Any],
    ) -> AttributionEvaluationRecord:
        from vestry.attribution.evaluation import ShadowEvaluationResult
        from vestry.attribution.observability import AttributionEvaluationRecord

        payload = MemoryService._parse_jsonb(row["payload"])
        if not isinstance(payload, dict):
            raise ValueError("Persisted attribution evaluation payload is invalid")
        created_at = row["created_at"]
        if not isinstance(created_at, datetime):
            raise ValueError("Persisted attribution evaluation timestamp is invalid")
        result = ShadowEvaluationResult.model_validate(payload)
        return AttributionEvaluationRecord.from_result(
            result,
            created_at=created_at,
        )

    async def get_attribution_evaluation_for_run(
        self,
        *,
        run_id: str,
        user_id: str | None = None,
    ) -> AttributionEvaluationRecord | None:
        """Return the newest evaluation for one run owned by the caller."""

        owner = user_id or self._default_user_id
        async with self._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT evaluation.payload, evaluation.created_at
                FROM rag_attribution_evaluations AS evaluation
                WHERE evaluation.run_id = $1
                  AND EXISTS (
                      SELECT 1
                      FROM rag_session_meta AS session
                      WHERE session.session_id = evaluation.session_id
                        AND session.user_id = $2
                  )
                ORDER BY evaluation.created_at DESC, evaluation.result_id DESC
                LIMIT 1
                """,
                run_id,
                owner,
            )
        if row is None:
            return None
        return self._attribution_evaluation_record_from_row(row)

    async def list_attribution_evaluations(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        evaluator_version: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AttributionEvaluationPage:
        """List immutable evaluation results within the caller's sessions."""

        from vestry.attribution.observability import AttributionEvaluationPage

        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200")
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if since is not None and until is not None and since >= until:
            raise ValueError("since must be earlier than until")
        owner = user_id or self._default_user_id
        predicate = """
            EXISTS (
                SELECT 1
                FROM rag_session_meta AS session
                WHERE session.session_id = evaluation.session_id
                  AND session.user_id = $1
            )
            AND ($2::text IS NULL OR evaluation.session_id = $2)
            AND ($3::text IS NULL OR evaluation.evaluator_version = $3)
            AND ($4::timestamptz IS NULL OR evaluation.created_at >= $4)
            AND ($5::timestamptz IS NULL OR evaluation.created_at < $5)
        """
        params = (owner, session_id, evaluator_version, since, until)
        async with self._connection() as conn:
            total = await conn.fetchval(
                f"""
                SELECT COUNT(*)
                FROM rag_attribution_evaluations AS evaluation
                WHERE {predicate}
                """,
                *params,
            )
            rows = await conn.fetch(
                f"""
                SELECT evaluation.payload, evaluation.created_at
                FROM rag_attribution_evaluations AS evaluation
                WHERE {predicate}
                ORDER BY evaluation.created_at DESC, evaluation.result_id DESC
                LIMIT $6 OFFSET $7
                """,
                *params,
                limit,
                offset,
            )
        return AttributionEvaluationPage(
            items=tuple(
                self._attribution_evaluation_record_from_row(row) for row in rows
            ),
            total=int(total or 0),
            limit=limit,
            offset=offset,
        )

    async def aggregate_attribution_evaluations(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        evaluator_version: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> AttributionEvaluationAggregate:
        """Aggregate all matching results exactly; no sampling or zero filling."""

        from vestry.attribution.observability import (
            AttributionEvaluationAccumulator,
        )

        if since is not None and until is not None and since >= until:
            raise ValueError("since must be earlier than until")
        owner = user_id or self._default_user_id
        accumulator = AttributionEvaluationAccumulator()
        async with self._connection() as conn, conn.transaction():
            rows = conn.cursor(
                """
                SELECT evaluation.payload, evaluation.created_at
                FROM rag_attribution_evaluations AS evaluation
                WHERE EXISTS (
                    SELECT 1
                    FROM rag_session_meta AS session
                    WHERE session.session_id = evaluation.session_id
                      AND session.user_id = $1
                )
                  AND ($2::text IS NULL OR evaluation.session_id = $2)
                  AND ($3::text IS NULL OR evaluation.evaluator_version = $3)
                  AND ($4::timestamptz IS NULL OR evaluation.created_at >= $4)
                  AND ($5::timestamptz IS NULL OR evaluation.created_at < $5)
                ORDER BY evaluation.created_at DESC, evaluation.result_id DESC
                """,
                owner,
                session_id,
                evaluator_version,
                since,
                until,
                prefetch=100,
            )
            async for row in rows:
                accumulator.record(self._attribution_evaluation_record_from_row(row))
        return accumulator.snapshot()

    async def store_interaction(self, interaction: Interaction) -> None:
        """
        Store canonical history, then build its retrieval projections.

        Turn execution uses the two explicit methods below so the canonical
        row is committed before the terminal tail dispatches embedding work.
        This combined method remains the compatibility contract for callers
        that require both phases before returning.
        """
        await self.store_interaction_history(interaction)
        await self.index_interaction(interaction)

    async def store_interaction_history(self, interaction: Interaction) -> None:
        """Commit the exact session-history row without external model I/O."""

        user_id = self._memory_owner_user_id(interaction)
        await self._store_to_conversations(
            interaction,
            user_id=user_id,
            embedding=None,
        )

    async def index_interaction(self, interaction: Interaction) -> None:
        """Idempotently build vector-backed projections from committed history."""

        user_id = self._memory_owner_user_id(interaction)
        embedding = await self._generate_embedding(
            interaction.query,
            input_type="document",
            user_id=user_id,
        )
        await self._store_to_conversations(
            interaction,
            user_id=user_id,
            embedding=embedding,
        )
        if self._use_tiered:
            await self.store_interaction_tiered(
                interaction,
                user_id=user_id,
                embedding=embedding,
            )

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
        embedding: str | None = None,
    ) -> None:
        """Store one interaction in the canonical conversation table."""
        import json as json_lib

        owner = user_id or self._interaction_user_id(interaction)
        answer_plain_text = (
            interaction.document.plain_text if interaction.document is not None else ""
        )

        thinking_steps_json = (
            json_lib.dumps(interaction.thinking_steps)
            if interaction.thinking_steps
            else None
        )
        document_json = (
            json_lib.dumps(interaction.document.model_dump(mode="json"))
            if interaction.document is not None
            else None
        )
        attribution_json = (
            json_lib.dumps(interaction.attribution.model_dump(mode="json"))
            if interaction.attribution is not None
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
            async with conn.transaction():
                await conn.execute(
                    """
                    INSERT INTO rag_conversations
                    (id, session_id, user_id, query, response_summary,
                     tools_used, output_schema,
                     answer_plain_text, thinking_steps, thinking_start_ms,
                     reasoning_text, interaction_kind, interaction_metadata,
                     tool_permissions, document, attribution,
                     embedding, success, created_at)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8,
                            $9::jsonb, $10, $11, $12, $13::jsonb, $14::jsonb,
                            $15::jsonb, $16::jsonb, $17::vector, $18, $19)
                    ON CONFLICT (id) DO UPDATE SET
                        user_id = EXCLUDED.user_id,
                        response_summary = EXCLUDED.response_summary,
                        tools_used = EXCLUDED.tools_used,
                        output_schema = EXCLUDED.output_schema,
                        answer_plain_text = EXCLUDED.answer_plain_text,
                        thinking_steps = EXCLUDED.thinking_steps,
                        thinking_start_ms = EXCLUDED.thinking_start_ms,
                        reasoning_text = EXCLUDED.reasoning_text,
                        interaction_kind = EXCLUDED.interaction_kind,
                        interaction_metadata = EXCLUDED.interaction_metadata,
                        tool_permissions = EXCLUDED.tool_permissions,
                        document = EXCLUDED.document,
                        attribution = EXCLUDED.attribution,
                        embedding = COALESCE(
                            EXCLUDED.embedding,
                            rag_conversations.embedding
                        ),
                        success = EXCLUDED.success
                    """,
                    interaction.interaction_id,
                    interaction.session_id,
                    owner,
                    interaction.query,
                    answer_plain_text,
                    interaction.tools_used,
                    interaction.output_schema,
                    answer_plain_text,
                    thinking_steps_json,
                    interaction.thinking_start_ms,
                    interaction.reasoning_text,
                    interaction.interaction_kind,
                    interaction_metadata_json,
                    tool_permissions_json,
                    document_json,
                    attribution_json,
                    embedding,
                    interaction.success,
                    interaction.created_at,
                )
                await conn.execute(
                    """
                    INSERT INTO rag_session_meta (session_id, user_id, title, updated_at)
                    VALUES ($1, $2, '', NOW())
                    ON CONFLICT (session_id) DO UPDATE SET
                        user_id = EXCLUDED.user_id,
                        updated_at = NOW()
                    WHERE rag_session_meta.user_id = EXCLUDED.user_id
                    """,
                    interaction.session_id,
                    owner,
                )

        logger.info(
            "interaction_stored",
            interaction_id=interaction.interaction_id,
            session_id=interaction.session_id,
            tools_used=interaction.tools_used,
            answer_text_len=len(answer_plain_text),
        )

    # ------------------------------------------------------------------
    # Tiered Write Methods
    # ------------------------------------------------------------------

    async def store_interaction_tiered(
        self,
        interaction: Interaction,
        *,
        user_id: str | None = None,
        embedding: str | None = None,
    ) -> None:
        """Write an interaction to rag_memory_short with importance_weight and TTL."""
        import json as json_lib

        owner = user_id or self._memory_owner_user_id(interaction)
        emb_str = embedding or await self._generate_embedding(
            interaction.query,
            input_type="document",
            user_id=owner,
        )
        answer_plain_text = (
            interaction.document.plain_text if interaction.document is not None else ""
        )

        thinking_steps_json = (
            json_lib.dumps(interaction.thinking_steps)
            if interaction.thinking_steps
            else None
        )
        document_json = (
            json_lib.dumps(interaction.document.model_dump(mode="json"))
            if interaction.document is not None
            else None
        )
        attribution_json = (
            json_lib.dumps(interaction.attribution.model_dump(mode="json"))
            if interaction.attribution is not None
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
                 answer_plain_text, thinking_steps, thinking_start_ms,
                 reasoning_text, interaction_kind, interaction_metadata,
                 tool_permissions, document, attribution,
                 embedding, success, importance_weight, created_at, expires_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9, $10,
                        $11, $12::jsonb, $13::jsonb, $14::jsonb, $15::jsonb,
                        $16::vector, $17, $18, $19::timestamptz,
                        $19::timestamptz + INTERVAL '7 days')
                ON CONFLICT (id) DO UPDATE SET
                    response_summary = EXCLUDED.response_summary,
                    tools_used = EXCLUDED.tools_used,
                    output_schema = EXCLUDED.output_schema,
                    answer_plain_text = EXCLUDED.answer_plain_text,
                    thinking_steps = EXCLUDED.thinking_steps,
                    thinking_start_ms = EXCLUDED.thinking_start_ms,
                    reasoning_text = EXCLUDED.reasoning_text,
                    interaction_kind = EXCLUDED.interaction_kind,
                    interaction_metadata = EXCLUDED.interaction_metadata,
                    tool_permissions = EXCLUDED.tool_permissions,
                    document = EXCLUDED.document,
                    attribution = EXCLUDED.attribution,
                    success = EXCLUDED.success
                """,
                interaction.interaction_id,
                interaction.session_id,
                interaction.query,
                answer_plain_text,
                interaction.tools_used,
                interaction.output_schema,
                answer_plain_text,
                thinking_steps_json,
                interaction.thinking_start_ms,
                interaction.reasoning_text,
                interaction.interaction_kind,
                interaction_metadata_json,
                tool_permissions_json,
                document_json,
                attribution_json,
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
        emb_str = await self._generate_embedding(
            embed_text,
            input_type="document",
            user_id=get_ledger_owner_user_id() or self._default_user_id,
        )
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
            f"{entity.entity_name} {entity.entity_type} {entity.entity_value or ''}",
            input_type="document",
            user_id=get_ledger_owner_user_id() or self._default_user_id,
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

            interactions = [
                self._interaction_from_rag_conversation_row(row) for row in rows
            ]

        logger.debug(
            "session_history_retrieved",
            session_id=session_id,
            count=len(interactions),
        )

        return interactions

    async def retrieve_interactions(
        self,
        interaction_ids: list[str],
        *,
        user_id: str | None = None,
    ) -> list[Interaction]:
        """Return an exact ordered Turn sidecar snapshot across thread forks."""

        if not interaction_ids:
            return []
        if len(set(interaction_ids)) != len(interaction_ids):
            raise ValueError("interaction_ids must be unique")
        owner = user_id or self._default_user_id
        async with self._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT c.*, f.vote AS feedback_vote
                FROM rag_conversations AS c
                LEFT JOIN rag_interaction_feedback AS f
                    ON f.interaction_id = c.id
                WHERE c.id = ANY($1::text[]) AND c.user_id = $2
                ORDER BY array_position($1::text[], c.id)
                """,
                interaction_ids,
                owner,
            )
        return [self._interaction_from_rag_conversation_row(row) for row in rows]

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
            return self._interaction_from_rag_conversation_row(row)

    async def recover_completed_interaction_from_events(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str | None = None,
    ) -> Interaction:
        """Repair a completed turn whose terminal event outlived its history row.

        Recovery is intentionally narrow: the session must belong to the
        caller, the requested interaction must equal the persisted run id, and
        a valid ``run_completed`` event with an attributed output must exist.
        No live ledger or model state is consulted.
        """

        from pydantic import TypeAdapter

        from vestry.runtime.chat_run_events import ChatRunEventStore
        from vestry.runtime.contracts import (
            ReasoningDeltaEvent,
            RunCompletedEvent,
            RunStartedEvent,
            RuntimeStreamEvent,
            ToolCallEvent,
            ToolResultEvent,
        )

        owner = user_id or self._default_user_id
        async with self._connection() as conn:
            owns_session = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM rag_session_meta
                    WHERE session_id = $1 AND user_id = $2
                )
                """,
                session_id,
                owner,
            )
        if not owns_session:
            raise KeyError(interaction_id)

        store = ChatRunEventStore(memory=self)
        records = await store.list_events(
            run_id=interaction_id,
            session_id=session_id,
            user_id=owner,
        )
        if not records:
            # Older local rows may predate event-level ownership. Session
            # ownership above remains the authorization boundary.
            records = await store.list_events(
                run_id=interaction_id,
                session_id=session_id,
            )
            if any(record.user_id not in (None, owner) for record in records):
                raise KeyError(interaction_id)

        adapter = TypeAdapter(RuntimeStreamEvent)
        # Event payloads came from PostgreSQL JSONB. Validate them through
        # Pydantic's JSON path so JSON arrays are restored into the canonical
        # frozen tuple fields used by AnswerDocument/Attribution snapshots.
        events = tuple(
            adapter.validate_json(json.dumps(record.event), strict=True)
            for record in records
        )
        terminal = next(
            (
                event
                for event in reversed(events)
                if isinstance(event, RunCompletedEvent)
            ),
            None,
        )
        if terminal is None or terminal.run_id != interaction_id:
            raise KeyError(interaction_id)
        started = next(
            (event for event in events if isinstance(event, RunStartedEvent)),
            None,
        )
        query = started.input if started is not None else ""
        response_text = terminal.output.document.plain_text.strip()
        tools_used: list[str] = []
        for event in events:
            if (
                isinstance(event, (ToolCallEvent, ToolResultEvent))
                and event.tool_name not in tools_used
            ):
                tools_used.append(event.tool_name)
        reasoning_text = "".join(
            event.delta for event in events if isinstance(event, ReasoningDeltaEvent)
        ).strip()
        created_at = records[0].created_at if records else None
        async with self._connection() as conn:
            exists = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM chat_turns
                    WHERE user_id = $1 AND session_id = $2 AND turn_id = $3
                )
                """,
                owner,
                session_id,
                interaction_id,
            )
        if not exists:
            raise KeyError(interaction_id)
        interaction = Interaction(
            interaction_id=interaction_id,
            session_id=session_id,
            query=query,
            response_summary=response_text[:1000],
            tools_used=tools_used,
            output_schema="attributed_answer_v2",
            thinking_steps=[record.event for record in records],
            reasoning_text=reasoning_text or None,
            document=terminal.output.document,
            attribution=terminal.output.attribution,
            interaction_kind="chat_turn",
            interaction_metadata={
                "user_id": owner,
                "recovered_from_terminal_events": True,
                "recovery_lineage": "chat_turns",
            },
            success=True,
            **({"created_at": created_at} if created_at is not None else {}),
        )
        await self._store_to_conversations(
            interaction,
            user_id=owner,
            embedding=None,
        )
        return await self.get_interaction(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=owner,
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
        if not self._embedder:
            logger.debug("similarity_search_skipped", reason="embedder_unavailable")
            return []

        owner = user_id or self._default_user_id
        embedding = (
            await self._embedder.embed(
                [query],
                input_type="query",
                user_id=owner,
            )
        ).embeddings[0]
        emb_str = f"[{','.join(str(x) for x in embedding)}]"

        async with self._connection() as conn:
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

            interactions: list[Interaction] = []
            for row in rows:
                try:
                    interaction = self._interaction_from_rag_conversation_row(
                        row,
                        similarity=float(row["similarity"]),
                    )
                except ValueError as exc:
                    logger.warning(
                        "similar_interaction_snapshot_invalid",
                        interaction_id=row["id"],
                        error_type=type(exc).__name__,
                    )
                    continue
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
        """Retrieve current-session context from canonical conversation rows."""
        session_history = await self.retrieve_session_history(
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
                       output_schema, answer_plain_text, thinking_steps,
                       thinking_start_ms, reasoning_text, interaction_kind,
                       interaction_metadata,
                       tool_permissions,
                       document, attribution, success, created_at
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
                interactions.append(self._interaction_from_rag_conversation_row(row))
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

        owner = user_id or self._default_user_id
        emb_str = await self._generate_embedding(
            query,
            input_type="query",
            user_id=owner,
        )
        if emb_str is None:
            return []

        where_clauses: list[str] = []
        params: list[Any] = [emb_str, k, decay_lambda]
        if exclude_session_id:
            params.append(exclude_session_id)
            where_clauses.append(f"l.session_id != ${len(params)}")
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

        owner = user_id or self._default_user_id
        emb_str = await self._generate_embedding(
            query,
            input_type="query",
            user_id=owner,
        )
        if emb_str is None:
            return []

        filters = ["confidence >= $2", "superseded_by IS NULL"]
        params: list[Any] = [emb_str, min_confidence, k]
        if entity_types:
            params.append(entity_types)
            filters.append(f"entity_type = ANY(${len(params)})")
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
        # 1. Current thread rows are retrieval sidecars only. Chat visibility is
        # owned by thread-local chat_turns/chat_protocol_records and projected
        # by the actor.
        owner = user_id or self._default_user_id
        session_history = await self.retrieve_session_history(
            session_id,
            limit=session_limit,
            user_id=owner,
        )
        session_history = _filter_session_context_interactions(session_history)
        # The remaining tiers are independent once session history has been
        # resolved. Run their database/embedding round-trips
        # together so chat admission pays the slowest tier rather than their
        # sum.
        async def _similar_interactions() -> list[Interaction]:
            if similar_limit <= 0:
                return []
            return await self.retrieve_similar(
                query,
                k=similar_limit,
                exclude_session_id=session_id,
                user_id=owner,
            )

        digests, entities, similar, curated_memories, dream_profile = (
            await asyncio.gather(
                self.retrieve_digests(
                    query,
                    k=digest_limit,
                    exclude_session_id=session_id,
                    user_id=owner,
                ),
                self.retrieve_entities(query, k=entity_limit, user_id=owner),
                _similar_interactions(),
                self._retrieve_curated_for_context(user_id=owner, query=query),
                self._retrieve_dream_profile_for_context(user_id=owner),
            )
        )
        similar_filtered = [
            interaction
            for interaction in similar
            if interaction.similarity is not None
            and interaction.similarity >= similarity_threshold
        ]
        dream_profile_title, dream_profile_markdown = dream_profile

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
        async with self._connection() as conn, conn.transaction():
            owner = user_id or self._default_user_id
            # Canonical chat state is thread-owned. Remove its mutable cursor
            # roots before the turn rows; inputs and protocol records then
            # cascade from the owned turns in the same transaction.
            await conn.execute(
                """
                DELETE FROM chat_session_turn_state
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM chat_protocol_thread_state
                WHERE thread_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM chat_turns
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM chat_thread_forks
                WHERE thread_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM chat_thread_metadata
                WHERE thread_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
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
            # Continuations and durable intent frontiers are private session
            # state. Delete the immutable physical-attempt audit first, then
            # the checkpoint root (which cascades its execution journal).
            await conn.execute(
                """
                DELETE FROM rag_intent_tool_execution_attempts
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM rag_tool_continuations
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM rag_intent_checkpoints
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM rag_tool_result_snapshots
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            await conn.execute(
                """
                DELETE FROM rag_posthoc_verifications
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
            # Session metadata is the lifecycle root for read cursors and the
            # post-terminal accounting tree. Its cascade removes that tree
            # before the accounting terminal FK would block event deletion.
            await conn.execute(
                """
                DELETE FROM rag_session_meta
                WHERE session_id = $1 AND user_id = $2
                """,
                session_id,
                owner,
            )
            # The event log owns transcript replay and unread attention. It
            # must not survive a successful user-owned session deletion.
            await conn.execute(
                """
                DELETE FROM chat_run_events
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
                WITH RECURSIVE combined_activity AS (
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
                prompt_edit_lineage AS (
                    SELECT
                        totals.session_id AS root_session_id,
                        totals.session_id
                    FROM activity_totals AS totals
                    WHERE NOT EXISTS (
                        SELECT 1
                        FROM chat_thread_forks AS parent_fork
                        WHERE parent_fork.user_id = $2
                          AND parent_fork.thread_id = totals.session_id
                          AND parent_fork.before_turn_id IS NOT NULL
                    )
                    UNION ALL
                    SELECT
                        lineage.root_session_id,
                        child_fork.thread_id
                    FROM prompt_edit_lineage AS lineage
                    JOIN chat_thread_forks AS child_fork
                      ON child_fork.user_id = $2
                     AND child_fork.forked_from_id = lineage.session_id
                     AND child_fork.before_turn_id IS NOT NULL
                ),
                lineage_leaf_activity AS (
                    SELECT
                        lineage.root_session_id,
                        totals.session_id,
                        totals.last_activity_at,
                        list_meta.archived_at,
                        ROW_NUMBER() OVER (
                            PARTITION BY lineage.root_session_id
                            ORDER BY totals.last_activity_at DESC,
                                     totals.session_id DESC
                        ) AS branch_rank
                    FROM prompt_edit_lineage AS lineage
                    JOIN activity_totals AS totals
                      ON totals.session_id = lineage.session_id
                    LEFT JOIN rag_session_meta AS list_meta
                      ON list_meta.session_id = totals.session_id
                     AND list_meta.user_id = $2
                    WHERE (
                        (
                            $3::boolean = TRUE
                            AND list_meta.archived_at IS NOT NULL
                        ) OR (
                            $3::boolean = FALSE
                            AND list_meta.archived_at IS NULL
                        )
                    )
                    AND NOT EXISTS (
                        SELECT 1
                        FROM chat_thread_forks AS child_fork
                        WHERE child_fork.user_id = $2
                          AND child_fork.forked_from_id = totals.session_id
                          AND child_fork.before_turn_id IS NOT NULL
                    )
                ),
                activity AS (
                    SELECT session_id, last_activity_at
                    FROM lineage_leaf_activity
                    WHERE branch_rank = 1
                    ORDER BY CASE
                        WHEN $3::boolean THEN archived_at
                        ELSE last_activity_at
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
                         AND m.automation_attempt_id IS NOT NULL
                        THEN EXISTS (
                            SELECT 1
                            FROM memory.automation_run_attempts attempt
                            WHERE attempt.id = CASE
                                WHEN m.automation_attempt_id ~* $5
                                THEN m.automation_attempt_id::uuid
                                ELSE NULL
                            END
                              AND attempt.user_id = $2
                              AND attempt.status IN ('running', 'needs_approval')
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
                _UUID_PATTERN,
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
                        (
                            COALESCE(title, '') = ''
                            AND title_updated_at IS NULL
                        )
                        OR COALESCE(title_status, '') IN ('', 'failed')
                        OR (
                            COALESCE(title_status, '') = 'pending'
                            AND title_updated_at < NOW() - INTERVAL '5 minutes'
                        )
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
        """Complete a live session title unless deletion or a manual title won."""
        async with self._connection() as conn:
            owner = user_id or self._default_user_id
            row = await conn.fetchrow(
                """
                UPDATE rag_session_meta
                SET
                    title = $3,
                    title_status = $4,
                    title_source = $5,
                    title_error = $6,
                    title_updated_at = NOW(),
                    updated_at = NOW()
                WHERE session_id = $1
                  AND user_id = $2
                  AND COALESCE(title_source, '') <> 'manual'
                  AND (
                    COALESCE(title, '') = ''
                    OR COALESCE(title_status, '') IN ('pending', 'failed')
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
                            c.answer_plain_text,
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
                INSERT INTO chat_session_read_state (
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
