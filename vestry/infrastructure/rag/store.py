"""
RAG Store - PostgreSQL + pgvector implementation.

Async vector store for tool descriptions, success cases, and domain knowledge.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

import asyncpg

from vestry.config import get_settings
from vestry.infrastructure.rag.collections import DEFAULT_COLLECTIONS
from vestry.infrastructure.rag.embeddings import VoyageEmbeddingFunction
from vestry.logging import get_logger

logger = get_logger(__name__)


class RagStore:
    """
    PostgreSQL + pgvector backed vector store for RAG.

    Collections (stored as 'collection' column):
    - agent_tools: Tool descriptions for LLM tool selection
    - success_cases: Historical successful query-tool mappings
    - domain_knowledge: Financial concepts and terminology

    Usage:
        store = RagStore()
        await store.initialize()  # Create tables if needed

        # Upsert documents
        await store.upsert("agent_tools", documents, metadatas, ids)

        # Query similar documents
        results = await store.query("agent_tools", "financial analysis", n_results=5)

        # Cleanup
        await store.close()
    """

    def __init__(
        self,
        dsn: str | None = None,
        use_voyage_embeddings: bool = True,
    ) -> None:
        settings = get_settings()
        self._dsn = dsn or settings.rag_dsn
        self._embedding_dim = settings.rag_embedding_dim

        if use_voyage_embeddings and settings.voyage_api_key:
            self._embedder = VoyageEmbeddingFunction()
        else:
            self._embedder = None
            logger.warning("rag_store_no_embedder", reason="voyage_api_key_not_configured")

        self._pool: asyncpg.Pool | None = None

    @property
    def collections(self) -> list[str]:
        """List of available collection names."""
        return [
            DEFAULT_COLLECTIONS.agent_tools,
            DEFAULT_COLLECTIONS.success_cases,
            DEFAULT_COLLECTIONS.domain_knowledge,
        ]

    async def initialize(self) -> None:
        """
        Initialize the database connection pool and create tables.

        Call this once at application startup.
        """
        await self._ensure_pool()
        await self._create_tables()
        logger.info("rag_store_initialized", dsn=self._dsn.split("@")[-1])  # Log without password

    async def close(self) -> None:
        """Close the connection pool."""
        if self._pool:
            await self._pool.close()
            self._pool = None
            logger.info("rag_store_closed")

    @asynccontextmanager
    async def _connection(self) -> AsyncGenerator[asyncpg.Connection, None]:
        """Get a connection from the pool."""
        await self._ensure_pool()
        async with self._pool.acquire() as conn:  # type: ignore
            yield conn

    async def _ensure_pool(self) -> None:
        """Ensure connection pool is created.

        See vestry/infrastructure/rag/memory.py for the rationale behind
        ``settings.rag_statement_cache_size`` — cloud (Supabase txn-mode
        pooler) must use 0, local can use asyncpg's default.
        """
        if self._pool is None:
            pool_kwargs: dict[str, int | None] = {}
            cache_size = get_settings().rag_statement_cache_size
            if cache_size is not None:
                pool_kwargs["statement_cache_size"] = cache_size
            self._pool = await asyncpg.create_pool(
                self._dsn,
                min_size=2,
                max_size=10,
                command_timeout=30,
                **pool_kwargs,
            )

    async def _create_tables(self) -> None:
        """Create the RAG tables and indexes if they don't exist."""
        async with self._connection() as conn:
            # Enable pgvector extension
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")

            # Create documents table
            await conn.execute(f"""
                CREATE TABLE IF NOT EXISTS rag_documents (
                    id TEXT PRIMARY KEY,
                    collection TEXT NOT NULL,
                    document TEXT NOT NULL,
                    metadata JSONB DEFAULT '{{}}',
                    embedding vector({self._embedding_dim}),
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                )
            """)

            # Create indexes
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_rag_documents_collection
                ON rag_documents (collection)
            """)

            # Create vector index (IVFFlat for approximate search)
            # Note: This index becomes effective after ~1000 vectors
            await conn.execute(f"""
                CREATE INDEX IF NOT EXISTS idx_rag_documents_embedding
                ON rag_documents
                USING ivfflat (embedding vector_cosine_ops)
                WITH (lists = 100)
            """)

            logger.info("rag_tables_created")

        # Create conversations table for memory system
        await self._create_conversations_table()

    async def _create_conversations_table(self) -> None:
        """
        Create the rag_conversations table for conversation memory.

        This is a separate table from rag_documents, optimized for:
        1. Session-based retrieval (WHERE session_id = $1)
        2. Cross-session semantic search (ORDER BY embedding <=> $1)
        3. Temporal queries (ORDER BY created_at DESC)
        """
        async with self._connection() as conn:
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

            # Ensure new columns exist for backward-compatible migrations
            await conn.execute("""
                ALTER TABLE rag_conversations 
                ADD COLUMN IF NOT EXISTS markdown TEXT
            """)

            await conn.execute("""
                ALTER TABLE rag_conversations 
                ADD COLUMN IF NOT EXISTS source_urls TEXT[]
            """)

            await conn.execute("""
                ALTER TABLE rag_conversations 
                ADD COLUMN IF NOT EXISTS thinking_steps JSONB
            """)

            await conn.execute("""
                ALTER TABLE rag_conversations 
                ADD COLUMN IF NOT EXISTS thinking_start_ms BIGINT
            """)

            # Note: "references" must be quoted as it's a PostgreSQL reserved keyword
            await conn.execute("""
                ALTER TABLE rag_conversations 
                ADD COLUMN IF NOT EXISTS "references" JSONB
            """)

            await conn.execute("""
                ALTER TABLE rag_conversations 
                ADD COLUMN IF NOT EXISTS formulas JSONB
            """)

            # Index for session-based retrieval (most common query pattern)
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_conversations_session
                ON rag_conversations (session_id)
            """)

            # Index for temporal ordering within sessions
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_conversations_created
                ON rag_conversations (created_at DESC)
            """)

            # Vector index for semantic search across sessions
            # IVFFlat becomes effective after ~1000 vectors
            await conn.execute(f"""
                CREATE INDEX IF NOT EXISTS idx_conversations_embedding
                ON rag_conversations
                USING ivfflat (embedding vector_cosine_ops)
                WITH (lists = 100)
            """)

            # Composite index for session + temporal queries
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_conversations_session_created
                ON rag_conversations (session_id, created_at DESC)
            """)

            logger.info("rag_conversations_table_created")

    async def upsert(
        self,
        collection_name: str,
        documents: list[str],
        metadatas: list[dict[str, Any]] | None = None,
        ids: list[str] | None = None,
    ) -> None:
        """
        Upsert documents into a collection.

        Args:
            collection_name: Name of the collection (e.g., 'agent_tools')
            documents: List of document texts
            metadatas: Optional list of metadata dicts
            ids: Optional list of document IDs (auto-generated if not provided)
        """
        if not documents:
            return

        if not self._embedder:
            raise RuntimeError("Embedder not configured. Set VOYAGE_API_KEY.")

        # Generate embeddings in a thread to avoid blocking the event loop
        import asyncio
        embeddings = await asyncio.to_thread(self._embedder, documents)

        # Prepare data
        if ids is None:
            import hashlib
            ids = [hashlib.sha256(doc.encode()).hexdigest()[:16] for doc in documents]

        if metadatas is None:
            metadatas = [{} for _ in documents]

        async with self._connection() as conn:
            # Use a transaction for batch upsert
            async with conn.transaction():
                for doc, meta, doc_id, emb in zip(documents, metadatas, ids, embeddings):
                    # Convert embedding list to pgvector string format
                    emb_str = f"[{','.join(str(x) for x in emb)}]"
                    await conn.execute("""
                        INSERT INTO rag_documents (id, collection, document, metadata, embedding, updated_at)
                        VALUES ($1, $2, $3, $4, $5::vector, NOW())
                        ON CONFLICT (id) DO UPDATE SET
                            document = EXCLUDED.document,
                            metadata = EXCLUDED.metadata,
                            embedding = EXCLUDED.embedding,
                            updated_at = NOW()
                    """, doc_id, collection_name, doc, json.dumps(meta), emb_str)

        logger.info(
            "rag_upsert_complete",
            collection=collection_name,
            document_count=len(documents),
        )

    async def upsert_validated_success_case(
        self,
        interaction: Any,
        *,
        user_id: str,
    ) -> None:
        """Materialize a thumbs-up assistant turn as a user-validated success case."""
        answer = (
            getattr(interaction, "markdown", None)
            or getattr(interaction, "response_summary", "")
            or ""
        ).strip()
        tools_used = list(getattr(interaction, "tools_used", []) or [])
        document = "\n".join(
            [
                f"Query: {interaction.query}",
                f"Tools: {', '.join(tools_used) if tools_used else 'none'}",
                "Validated by user feedback: thumbs_up",
                f"Answer: {answer or interaction.response_summary}",
            ]
        )
        await self.upsert(
            collection_name=DEFAULT_COLLECTIONS.success_cases,
            documents=[document],
            metadatas=[
                {
                    "source_interaction_id": interaction.interaction_id,
                    "session_id": interaction.session_id,
                    "feedback_vote": 1,
                    "validated": True,
                    "tools_used": tools_used,
                    "query_preview": interaction.query[:100],
                    "created_from": "user_feedback",
                    "owner_user_id": user_id,
                    "visibility_scope": "private",
                }
            ],
            ids=[f"case:feedback:{interaction.interaction_id}"],
        )

    async def mark_success_case_validation(
        self,
        *,
        interaction_id: str,
        validated: bool,
    ) -> None:
        """Mark a derived feedback success-case document valid or invalid."""
        async with self._connection() as conn:
            await conn.execute(
                """
                UPDATE rag_documents
                SET metadata = jsonb_set(
                        COALESCE(metadata, '{}'::jsonb),
                        '{validated}',
                        to_jsonb($2::boolean),
                        true
                    ),
                    updated_at = NOW()
                WHERE id = $1 AND collection = $3
                """,
                f"case:feedback:{interaction_id}",
                validated,
                DEFAULT_COLLECTIONS.success_cases,
            )

    async def query(
        self,
        collection_name: str,
        query_text: str,
        n_results: int = 6,
        filter_dict: dict[str, Any] | None = None,
        owner_user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Query similar documents from a collection.

        Args:
            collection_name: Name of the collection to query
            query_text: Query text to find similar documents
            n_results: Maximum number of results to return
            filter_dict: Optional metadata filter (e.g., {"tool_type": "data"})
                         Filters on JSONB metadata column using @> containment.
            owner_user_id: Current data tenant for private success-case filtering.

        Returns:
            List of dicts with 'id', 'document', 'metadata', 'similarity' keys
        """
        if not self._embedder:
            raise RuntimeError("Embedder not configured. Set VOYAGE_API_KEY.")

        # Generate query embedding in a thread to avoid blocking the event loop
        import asyncio
        query_embedding = (await asyncio.to_thread(self._embedder, [query_text]))[0]
        emb_str = f"[{','.join(str(x) for x in query_embedding)}]"

        filter_json = json.dumps(filter_dict) if filter_dict else None
        async with self._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    id,
                    document,
                    metadata,
                    1 - (embedding <=> $1::vector) AS similarity
                FROM rag_documents
                WHERE collection = $2
                  AND ($4::jsonb IS NULL OR metadata @> $4::jsonb)
                  AND NOT (
                      $2 = 'success_cases'
                      AND metadata @> '{"validated": false}'::jsonb
                  )
                  AND (
                      $2 <> 'success_cases'
                      OR metadata->>'visibility_scope' = 'global'
                      OR (
                          $5::text IS NOT NULL
                          AND metadata->>'owner_user_id' = $5::text
                      )
                      OR (
                          $5::text IS NOT NULL
                          AND metadata->>'created_from' = 'user_feedback'
                          AND metadata->>'owner_user_id' IS NULL
                          AND EXISTS (
                              SELECT 1
                              FROM rag_conversations AS source_interaction
                              WHERE source_interaction.id =
                                    metadata->>'source_interaction_id'
                                AND source_interaction.user_id = $5::text
                          )
                      )
                      OR (
                          metadata->>'visibility_scope' IS NULL
                          AND metadata->>'owner_user_id' IS NULL
                          AND metadata->>'created_from'
                              IS DISTINCT FROM 'user_feedback'
                      )
                  )
                ORDER BY embedding <=> $1::vector
                LIMIT $3
                """,
                emb_str,
                collection_name,
                n_results,
                filter_json,
                owner_user_id,
            )

        results = []
        for row in rows:
            results.append({
                "id": row["id"],
                "document": row["document"],
                "metadata": json.loads(row["metadata"]) if row["metadata"] else {},
                "similarity": float(row["similarity"]),
            })

        # Log with detailed info for debugging two-phase tool selection
        logger.info(
            "rag_store_query_complete",
            collection=collection_name,
            query_preview=query_text[:50],
            result_count=len(results),
            filter_dict=filter_dict,
            owner_scoped=collection_name == DEFAULT_COLLECTIONS.success_cases,
            top_similarity=round(results[0]["similarity"], 3) if results else None,
            bottom_similarity=round(results[-1]["similarity"], 3) if results else None,
        )

        return results

    async def delete(
        self,
        collection_name: str,
        ids: list[str] | None = None,
    ) -> int:
        """
        Delete documents from a collection.

        Args:
            collection_name: Name of the collection
            ids: Optional list of document IDs to delete.
                 If None, deletes ALL documents in the collection.

        Returns:
            Number of documents deleted
        """
        async with self._connection() as conn:
            if ids:
                result = await conn.execute("""
                    DELETE FROM rag_documents
                    WHERE collection = $1 AND id = ANY($2)
                """, collection_name, ids)
            else:
                result = await conn.execute("""
                    DELETE FROM rag_documents
                    WHERE collection = $1
                """, collection_name)

        # Parse "DELETE N" result
        deleted = int(result.split()[-1])
        logger.info(
            "rag_delete_complete",
            collection=collection_name,
            deleted_count=deleted,
        )
        return deleted

    async def count(self, collection_name: str | None = None) -> int:
        """
        Count documents in a collection or all collections.

        Args:
            collection_name: Optional collection name. If None, counts all.

        Returns:
            Document count
        """
        async with self._connection() as conn:
            if collection_name:
                row = await conn.fetchrow("""
                    SELECT COUNT(*) as cnt FROM rag_documents WHERE collection = $1
                """, collection_name)
            else:
                row = await conn.fetchrow("SELECT COUNT(*) as cnt FROM rag_documents")

        return row["cnt"] if row else 0


# Synchronous wrapper for compatibility with existing code
class SyncRagStore:
    """
    Synchronous wrapper around async RagStore.

    For use in non-async contexts (e.g., initial tool loading scripts).
    """

    def __init__(self, dsn: str | None = None):
        self._async_store = RagStore(dsn=dsn)

    def query(
        self,
        collection_name: str,
        query_text: str,
        n_results: int = 6,
        filter_dict: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Synchronous query wrapper."""
        import asyncio

        async def _query():
            await self._async_store._ensure_pool()
            return await self._async_store.query(
                collection_name, query_text, n_results, filter_dict
            )

        return asyncio.get_event_loop().run_until_complete(_query())

    def upsert(
        self,
        collection_name: str,
        documents: list[str],
        metadatas: list[dict[str, Any]] | None = None,
        ids: list[str] | None = None,
    ) -> None:
        """Synchronous upsert wrapper."""
        import asyncio

        async def _upsert():
            await self._async_store._ensure_pool()
            await self._async_store.upsert(collection_name, documents, metadatas, ids)

        asyncio.get_event_loop().run_until_complete(_upsert())

    @property
    def collections(self) -> list[str]:
        return self._async_store.collections
