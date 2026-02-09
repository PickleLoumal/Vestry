"""
Memory Service for conversation history.

Provides conversation memory backed by the rag_conversations table,
enabling both session-based and semantic retrieval of past interactions.

Verification Context Cache:
    In-memory TTL cache keyed by session_id for storing quant/scout data
    between pipeline completion and later /agents/verify calls.
"""

from __future__ import annotations

import time as _time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, AsyncGenerator

import asyncpg

from vestry.config import get_settings
from vestry.infrastructure.rag.embeddings import VoyageEmbeddingFunction
from vestry.infrastructure.rag.models import Interaction, MemoryContext
from vestry.logging import get_logger

if TYPE_CHECKING:
    pass

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Verification Context (in-memory TTL cache)
# ---------------------------------------------------------------------------

_VERIFICATION_TTL_SECONDS = 3600  # 1 hour


@dataclass
class VerificationContext:
    """Cached context for post-hoc verification via /agents/verify."""

    quant_data: dict[str, Any] | None = None
    scout_data: dict[str, Any] | None = None
    references: list[dict[str, Any]] | None = None
    markdown: str | None = None
    stored_at: float = field(default_factory=_time.time)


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
    ) -> None:
        """
        Initialize the MemoryService.

        Args:
            dsn: PostgreSQL connection string. Defaults to settings.rag_dsn
            use_voyage_embeddings: Whether to use Voyage AI for embeddings
        """
        settings = get_settings()
        self._dsn = dsn or settings.rag_dsn
        self._embedding_dim = settings.rag_embedding_dim

        if use_voyage_embeddings and settings.voyage_api_key:
            self._embedder = VoyageEmbeddingFunction()
        else:
            self._embedder = None
            logger.warning("memory_service_no_embedder", reason="voyage_api_key_not_configured")

        self._pool: asyncpg.Pool | None = None
        self._table_ensured: bool = False
        # In-memory verification context cache (session_id → VerificationContext)
        self._verification_cache: dict[str, VerificationContext] = {}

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

        # Create conversations table
        await conn.execute(f"""
            CREATE TABLE IF NOT EXISTS rag_conversations (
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
                embedding vector({self._embedding_dim}),
                success BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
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

        # Create indexes
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_session
            ON rag_conversations (session_id)
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_created
            ON rag_conversations (created_at DESC)
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_conversations_session_created
            ON rag_conversations (session_id, created_at DESC)
        """)

        logger.debug("rag_conversations_table_ensured")

    # ------------------------------------------------------------------
    # Verification Context Cache
    # ------------------------------------------------------------------

    async def store_verification_context(
        self,
        session_id: str,
        quant_data: dict[str, Any] | None = None,
        scout_data: dict[str, Any] | None = None,
        references: list[dict[str, Any]] | None = None,
        markdown: str | None = None,
    ) -> None:
        """
        Cache quant/scout data for later verification via /agents/verify.

        Stored in-memory with a 1-hour TTL. Evicts stale entries on write.

        Args:
            session_id: Session identifier (key).
            quant_data: Serialized QuantReport dict.
            scout_data: Serialized IntelligencePayload dict.
            references: Serialized DataReference list.
            markdown: The markdown response to verify.
        """
        # Evict stale entries
        now = _time.time()
        stale = [
            k for k, v in self._verification_cache.items()
            if now - v.stored_at > _VERIFICATION_TTL_SECONDS
        ]
        for k in stale:
            del self._verification_cache[k]

        self._verification_cache[session_id] = VerificationContext(
            quant_data=quant_data,
            scout_data=scout_data,
            references=references,
            markdown=markdown,
            stored_at=now,
        )
        logger.debug(
            "verification_context_stored",
            session_id=session_id,
            cache_size=len(self._verification_cache),
        )

    async def get_verification_context(
        self,
        session_id: str,
    ) -> VerificationContext | None:
        """
        Retrieve cached verification context for a session.

        Returns None if not found or expired.

        Args:
            session_id: Session identifier.

        Returns:
            VerificationContext or None.
        """
        ctx = self._verification_cache.get(session_id)
        if ctx is None:
            return None
        if _time.time() - ctx.stored_at > _VERIFICATION_TTL_SECONDS:
            del self._verification_cache[session_id]
            return None
        return ctx

    async def close(self) -> None:
        """Close the connection pool."""
        if self._pool:
            await self._pool.close()
            self._pool = None
            self._verification_cache.clear()
            logger.info("memory_service_closed")

    @asynccontextmanager
    async def _connection(self) -> AsyncGenerator[asyncpg.Connection, None]:
        """Get a connection from the pool, ensuring table exists on first use."""
        await self._ensure_pool()
        if not self._table_ensured:
            async with self._pool.acquire() as conn:  # type: ignore[union-attr]
                await self._create_table_if_needed(conn)
            self._table_ensured = True
        async with self._pool.acquire() as conn:  # type: ignore[union-attr]
            yield conn

    async def _ensure_pool(self) -> None:
        """Ensure connection pool is created."""
        if self._pool is None:
            self._pool = await asyncpg.create_pool(
                self._dsn,
                min_size=1,
                max_size=5,
                command_timeout=30,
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

    async def store_interaction(self, interaction: Interaction) -> None:
        """
        Store an interaction to the rag_conversations table.

        Generates an embedding for the query to enable semantic search.

        Args:
            interaction: The Interaction to store
        """
        import asyncio
        import json as json_lib

        emb_str: str | None = None
        if self._embedder:
            # Generate embedding in a thread to avoid blocking the event loop
            embedding = (await asyncio.to_thread(self._embedder, [interaction.query]))[0]
            emb_str = f"[{','.join(str(x) for x in embedding)}]"

        # Convert thinking_steps list to JSON string for JSONB storage
        thinking_steps_json = (
            json_lib.dumps(interaction.thinking_steps)
            if interaction.thinking_steps
            else None
        )

        # Convert references list to JSON string for JSONB storage
        references_json = (
            json_lib.dumps(interaction.references)
            if interaction.references
            else None
        )

        # Convert formulas dict to JSON string for JSONB storage
        formulas_json = (
            json_lib.dumps(interaction.formulas)
            if interaction.formulas
            else None
        )

        async with self._connection() as conn:
            await conn.execute(
                """
                INSERT INTO rag_conversations
                (id, session_id, query, response_summary, tools_used, output_schema, markdown, source_urls, thinking_steps, thinking_start_ms, "references", formulas, embedding, success, created_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11::jsonb, $12::jsonb, $13::vector, $14, $15)
                ON CONFLICT (id) DO UPDATE SET
                    response_summary = EXCLUDED.response_summary,
                    tools_used = EXCLUDED.tools_used,
                    output_schema = EXCLUDED.output_schema,
                    markdown = EXCLUDED.markdown,
                    source_urls = EXCLUDED.source_urls,
                    thinking_steps = EXCLUDED.thinking_steps,
                    thinking_start_ms = EXCLUDED.thinking_start_ms,
                    "references" = EXCLUDED."references",
                    formulas = EXCLUDED.formulas,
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
                references_json,
                formulas_json,
                emb_str,
                interaction.success,
                interaction.created_at,
            )

        logger.info(
            "interaction_stored",
            interaction_id=interaction.interaction_id,
            session_id=interaction.session_id,
            tools_used=interaction.tools_used,
            markdown_len=len(interaction.markdown or ""),
        )

    async def retrieve_session_history(
        self,
        session_id: str,
        limit: int = 10,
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
            rows = await conn.fetch(
                """
                SELECT id, session_id, query, response_summary, tools_used,
                       output_schema, markdown, source_urls, thinking_steps,
                       thinking_start_ms, "references", formulas, success, created_at
                FROM rag_conversations
                WHERE session_id = $1
                ORDER BY created_at DESC
                LIMIT $2
                """,
                session_id,
                limit,
            )

        interactions = []
        for row in rows:
            thinking_steps = self._parse_jsonb(row["thinking_steps"])
            references = self._parse_jsonb(row["references"])
            formulas = self._parse_jsonb(row["formulas"])

            interactions.append(
                Interaction(
                    interaction_id=row["id"],
                    session_id=row["session_id"],
                    query=row["query"],
                    response_summary=row["response_summary"],
                    tools_used=row["tools_used"] or [],
                    output_schema=row["output_schema"],
                    markdown=row.get("markdown"),
                    source_urls=row.get("source_urls") or [],
                    thinking_steps=thinking_steps,
                    thinking_start_ms=row.get("thinking_start_ms"),
                    references=references,
                    formulas=formulas,
                    success=row["success"],
                    created_at=row["created_at"],
                )
            )

        logger.debug(
            "session_history_retrieved",
            session_id=session_id,
            count=len(interactions),
        )

        return interactions

    async def retrieve_similar(
        self,
        query: str,
        k: int = 3,
        exclude_session_id: str | None = None,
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
        import json as json_lib
        import asyncio

        if not self._embedder:
            logger.debug("similarity_search_skipped", reason="embedder_unavailable")
            return []

        # Generate query embedding in a thread to avoid blocking the event loop
        embedding = (await asyncio.to_thread(self._embedder, [query]))[0]
        emb_str = f"[{','.join(str(x) for x in embedding)}]"

        async with self._connection() as conn:
            if exclude_session_id:
                rows = await conn.fetch(
                    """
                    SELECT id, session_id, query, response_summary, tools_used,
                           output_schema, markdown, source_urls, success, created_at,
                           1 - (embedding <=> $1::vector) AS similarity
                    FROM rag_conversations
                    WHERE session_id != $3
                    ORDER BY embedding <=> $1::vector
                    LIMIT $2
                    """,
                    emb_str,
                    k,
                    exclude_session_id,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT id, session_id, query, response_summary, tools_used,
                           output_schema, markdown, source_urls, success, created_at,
                           1 - (embedding <=> $1::vector) AS similarity
                    FROM rag_conversations
                    ORDER BY embedding <=> $1::vector
                    LIMIT $2
                    """,
                    emb_str,
                    k,
                )

        interactions = []
        for row in rows:
            interactions.append(
                Interaction(
                    interaction_id=row["id"],
                    session_id=row["session_id"],
                    query=row["query"],
                    response_summary=row["response_summary"],
                    tools_used=row["tools_used"] or [],
                    output_schema=row["output_schema"],
                    markdown=row.get("markdown"),
                    source_urls=row.get("source_urls") or [],
                    success=row["success"],
                    created_at=row["created_at"],
                    similarity=float(row["similarity"]),
                )
            )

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
    ) -> MemoryContext:
        """
        Combined retrieval: session history + semantic search.

        This is the main method for retrieving conversation context
        before executing a new query. It combines:
        1. Recent interactions from the same session (for continuity)
        2. Semantically similar interactions from other sessions (for learning)

        Args:
            session_id: The current session identifier
            query: The new query to find context for
            session_limit: Max interactions from current session
            similar_limit: Max similar interactions from other sessions
            similarity_threshold: Minimum similarity score for cross-session results

        Returns:
            MemoryContext combining both retrieval strategies
        """
        # Retrieve session history
        session_history = await self.retrieve_session_history(
            session_id,
            limit=session_limit,
        )

        # Retrieve similar interactions from OTHER sessions
        # (exclude current session to avoid duplicates)
        similar_across_sessions = await self.retrieve_similar(
            query,
            k=similar_limit,
            exclude_session_id=session_id,
        )

        # Filter by similarity threshold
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

    async def delete_session(self, session_id: str) -> int:
        """
        Delete all interactions from a session.

        Args:
            session_id: The session to delete

        Returns:
            Number of interactions deleted
        """
        async with self._connection() as conn:
            result = await conn.execute(
                """
                DELETE FROM rag_conversations
                WHERE session_id = $1
                """,
                session_id,
            )

        deleted = int(result.split()[-1])
        logger.info(
            "session_deleted",
            session_id=session_id,
            deleted_count=deleted,
        )
        return deleted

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

    async def get_session_ids(self, limit: int = 100) -> list[str]:
        """
        Get list of distinct session IDs, ordered by most recent activity.

        Args:
            limit: Maximum number of sessions to return

        Returns:
            List of session IDs
        """
        async with self._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT session_id, MAX(created_at) as last_activity
                FROM rag_conversations
                GROUP BY session_id
                ORDER BY last_activity DESC
                LIMIT $1
                """,
                limit,
            )

        return [row["session_id"] for row in rows]
