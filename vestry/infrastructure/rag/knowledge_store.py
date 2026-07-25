"""
Knowledge Store - dedicated CFO/financial knowledge vector store.

Backed by PostgreSQL + pgvector, separate from rag_documents.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

import asyncpg

from vestry.config import get_settings
from vestry.infrastructure.rag.embeddings import VoyageEmbeddingFunction
from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.logging import get_logger

logger = get_logger(__name__)


class KnowledgeStore:
    """
    PostgreSQL + pgvector backed store for CFO knowledge.

    Usage:
        store = KnowledgeStore()
        await store.initialize()
        await store.upsert(entries)
        results = await store.search("runway target", category="cfo", source="finance_reference")
    """

    def __init__(
        self,
        dsn: str | None = None,
        use_voyage_embeddings: bool = True,
    ) -> None:
        settings = get_settings()
        self._dsn = dsn or settings.rag_dsn
        self._embedding_dim = settings.rag_embedding_dim

        if use_voyage_embeddings:
            self._embedder = VoyageEmbeddingFunction()
        else:
            self._embedder = None

        self._pool: asyncpg.Pool | None = None
        self._table_ensured = False

    async def initialize(self) -> None:
        """Initialize the database connection pool."""
        await self._ensure_pool()
        logger.info("knowledge_store_initialized", dsn=self._dsn.split("@")[-1])

    async def close(self) -> None:
        """Close the connection pool."""
        if self._pool:
            await self._pool.close()
            self._pool = None
            logger.info("knowledge_store_closed")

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
                min_size=1,
                max_size=5,
                command_timeout=30,
                **pool_kwargs,
            )

    async def _create_table_if_needed(self, conn: asyncpg.Connection) -> None:
        """Create rag_knowledge table and indexes if they don't exist."""
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")

        await conn.execute(f"""
            CREATE TABLE IF NOT EXISTS rag_knowledge (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                tags TEXT[] DEFAULT '{{}}',
                metadata JSONB DEFAULT '{{}}',
                embedding vector({self._embedding_dim}),
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_knowledge_category
            ON rag_knowledge (category)
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_knowledge_source
            ON rag_knowledge (source)
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_knowledge_tags
            ON rag_knowledge USING GIN (tags)
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_knowledge_embedding
            ON rag_knowledge USING ivfflat (embedding vector_cosine_ops)
            WITH (lists = 50)
        """)

        logger.info("rag_knowledge_table_ensured")

    @staticmethod
    def _parse_jsonb(value: Any) -> dict[str, Any]:
        """Parse JSONB values returned by asyncpg safely."""
        if value is None:
            return {}
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (json.JSONDecodeError, TypeError):
                return {}
        return {}

    @staticmethod
    def _format_embedding_text(entry: KnowledgeEntry) -> str:
        return f"{entry.title}\n\n{entry.content}".strip()

    async def upsert(self, entries: list[KnowledgeEntry]) -> int:
        """Insert or update knowledge entries."""
        if not entries:
            return 0

        if not self._embedder:
            raise RuntimeError("Embedder not configured. Set VOYAGE_API_KEY.")

        documents = [self._format_embedding_text(entry) for entry in entries]
        embeddings = (
            await self._embedder.embed(
                documents,
                input_type="document",
            )
        ).embeddings

        async with self._connection() as conn:
            async with conn.transaction():
                for entry, embedding in zip(entries, embeddings):
                    emb_str = f"[{','.join(str(x) for x in embedding)}]"
                    await conn.execute(
                        """
                        INSERT INTO rag_knowledge (
                            id,
                            category,
                            source,
                            title,
                            content,
                            tags,
                            metadata,
                            embedding,
                            updated_at
                        )
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8::vector, NOW())
                        ON CONFLICT (id) DO UPDATE SET
                            category = EXCLUDED.category,
                            source = EXCLUDED.source,
                            title = EXCLUDED.title,
                            content = EXCLUDED.content,
                            tags = EXCLUDED.tags,
                            metadata = EXCLUDED.metadata,
                            embedding = EXCLUDED.embedding,
                            updated_at = NOW()
                        """,
                        entry.id,
                        entry.category,
                        entry.source,
                        entry.title,
                        entry.content,
                        entry.tags,
                        json.dumps(entry.metadata),
                        emb_str,
                    )

        logger.info("knowledge_store_upsert_complete", entry_count=len(entries))
        return len(entries)

    async def search(
        self,
        query: str,
        category: str | None = None,
        source: str | None = None,
        tags: list[str] | None = None,
        k: int = 4,
    ) -> list[KnowledgeEntry]:
        """Semantic search with optional filters."""
        if not query:
            return []

        if not self._embedder:
            raise RuntimeError("Embedder not configured. Set VOYAGE_API_KEY.")

        query_embedding = (
            await self._embedder.embed(
                [query],
                input_type="query",
            )
        ).embeddings[0]
        emb_str = f"[{','.join(str(x) for x in query_embedding)}]"

        where_clauses: list[str] = []
        params: list[Any] = [emb_str]

        if category:
            where_clauses.append(f"category = ${len(params) + 1}")
            params.append(category)

        if source:
            where_clauses.append(f"source = ${len(params) + 1}")
            params.append(source)

        if tags:
            where_clauses.append(f"tags && ${len(params) + 1}")
            params.append(tags)

        params.append(k)
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        query_sql = f"""
            SELECT
                id,
                category,
                source,
                title,
                content,
                tags,
                metadata,
                created_at,
                updated_at,
                1 - (embedding <=> $1::vector) AS similarity
            FROM rag_knowledge
            {where_sql}
            ORDER BY embedding <=> $1::vector
            LIMIT ${len(params)}
        """

        async with self._connection() as conn:
            rows = await conn.fetch(query_sql, *params)

        results: list[KnowledgeEntry] = []
        for row in rows:
            results.append(
                KnowledgeEntry(
                    id=row["id"],
                    category=row["category"],
                    source=row["source"],
                    title=row["title"],
                    content=row["content"],
                    tags=row["tags"] or [],
                    metadata=self._parse_jsonb(row["metadata"]),
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    similarity=float(row["similarity"]) if row["similarity"] is not None else None,
                )
            )

        logger.info(
            "knowledge_store_search_complete",
            query_preview=query[:50],
            result_count=len(results),
            category=category,
            source=source,
            tags=tags,
        )
        return results
