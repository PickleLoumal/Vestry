"""Curated memory service — Vestry's fourth memory tier (PR2).

Backs the ``rag_memory_curated`` table created by
``MemoryService._create_curated_table_if_needed``. This service is
intentionally storage-only:

- It does NOT decide *when* to write (the post-turn memory extractor owns that
  policy and calls ``write``).
- It does NOT format prompts (PR1's ``memory_taxonomy`` module owns the
  prompt fragments; ``MemoryContext.to_prompt_context`` owns rendering).
- It does NOT own connection-pool lifecycle. Pools are injected from
  ``MemoryService`` so we do not double-create asyncpg pools in the same
  process.

The shape mirrors Claude Code's `memdir` semantics where useful:
- ``title`` plays the role of CC frontmatter ``description`` (a one-line
  selector for LLM-driven manifest pickers in PR3).
- ``last_referenced_at`` plays the role of CC ``mtime`` for freshness notes.
- ``superseded_by`` reuses the chain pattern already established by
  ``rag_memory_entity`` so old conclusions stay auditable rather than
  being silently overwritten.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Literal
from uuid import UUID

import asyncpg

from vestry.infrastructure.rag.models import CuratedMemory
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.infrastructure.rag.embeddings import VoyageEmbeddingFunction
    from vestry.infrastructure.rag.memory import MemoryService

logger = get_logger(__name__)


# We can't import ``MEMORY_TYPES`` from ``vestry.orchestrator.prompts.memory_taxonomy``
# at module scope: that path triggers ``vestry.orchestrator.__init__``, which
# imports ``Orchestrator`` → ``vestry.infrastructure.rag`` → us, creating a
# circular import. The validator below resolves the tuple lazily on first use
# so the source of truth for memory types stays in the prompt module.
_VALID_MEMORY_TYPES_CACHE: frozenset[str] | None = None
_VALID_SOURCES: frozenset[str] = frozenset(
    {"agent_inline", "agent_extract", "user_edit", "consolidation"}
)


def _valid_memory_types() -> frozenset[str]:
    global _VALID_MEMORY_TYPES_CACHE
    if _VALID_MEMORY_TYPES_CACHE is None:
        from vestry.orchestrator.prompts.memory_taxonomy import MEMORY_TYPES

        _VALID_MEMORY_TYPES_CACHE = frozenset(MEMORY_TYPES)
    return _VALID_MEMORY_TYPES_CACHE


class CuratedMemoryService:
    """CRUD + retrieval over ``rag_memory_curated``.

    All public methods are coroutines. The connection pool and embedder
    are *borrowed* from the enclosing ``MemoryService`` rather than owned
    here — this keeps a single asyncpg pool per process and ensures the
    ``rag_memory_curated`` table has been ensured before any read/write
    runs (table creation lives in ``MemoryService._connection``).

    The plan calls this "injected" but the runtime relationship is
    intentionally tight: a ``CuratedMemoryService`` without its parent
    ``MemoryService`` cannot function, so re-using the parent's
    connection lifecycle is safer than re-deriving it.
    """

    def __init__(
        self,
        *,
        memory_service: "MemoryService",
        embedder: "VoyageEmbeddingFunction | None" = None,
    ) -> None:
        self._memory = memory_service
        # Default to the memory service's embedder so single-source rotation
        # works automatically. Tests can override.
        self._embedder = embedder if embedder is not None else memory_service._embedder

    def _connection(self):
        """Acquire a pooled connection via the parent ``MemoryService``.

        Returns the same async-context-manager type — ensuring on-first-use
        table creation runs before any curated read/write hits Postgres.
        """
        return self._memory._connection()

    @asynccontextmanager
    async def _conn_or_borrow(
        self, conn: asyncpg.Connection | None
    ) -> AsyncIterator[asyncpg.Connection]:
        """Yield ``conn`` if non-None, else acquire a fresh pooled one.

        Lets revision-aware profile tools compose ``write`` / ``supersede`` /
        ``delete`` inside an outer transaction — the apply phase needs
        every op to land on the same connection so its
        ``BEGIN/COMMIT`` envelope is honored. Backward compatible:
        existing callers passing nothing get the original behavior.
        """
        if conn is not None:
            yield conn
            return
        async with self._connection() as fresh:
            yield fresh

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_memory_type(memory_type: str) -> None:
        valid = _valid_memory_types()
        if memory_type not in valid:
            raise ValueError(
                f"unknown curated memory_type {memory_type!r}; "
                f"expected one of {sorted(valid)}"
            )

    @staticmethod
    def _validate_source(source: str) -> None:
        if source not in _VALID_SOURCES:
            raise ValueError(
                f"unknown curated source {source!r}; "
                f"expected one of {sorted(_VALID_SOURCES)}"
            )

    async def _embed(
        self,
        text: str,
        *,
        input_type: Literal["query", "document"],
        user_id: str,
    ) -> str | None:
        """Return the pgvector literal for ``text``, or ``None`` if no
        embedder is configured. Same on-the-wire format as the rest of
        ``MemoryService`` (``[v1,v2,...]``)."""
        if not self._embedder:
            return None
        vector = (
            await self._embedder.embed(
                [text],
                input_type=input_type,
                user_id=user_id,
            )
        ).embeddings[0]
        return f"[{','.join(str(x) for x in vector)}]"

    @staticmethod
    def _row_to_model(row: asyncpg.Record) -> CuratedMemory:
        superseded = row["superseded_by"]
        return CuratedMemory(
            id=row["id"],
            user_id=row["user_id"],
            memory_type=row["memory_type"],
            title=row["title"],
            body=row["body"],
            source=row["source"],
            source_session_id=row["source_session_id"],
            confidence=float(row["confidence"]),
            superseded_by=superseded,
            last_referenced_at=row["last_referenced_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    # ------------------------------------------------------------------
    # Write path
    # ------------------------------------------------------------------

    async def write(
        self,
        *,
        user_id: str,
        memory_type: str,
        title: str,
        body: str,
        source: str,
        source_session_id: str | None = None,
        confidence: float = 0.8,
        conn: asyncpg.Connection | None = None,
    ) -> CuratedMemory:
        """Insert a new curated memory row and return it.

        The row's id is server-generated (``gen_random_uuid()``). The
        embedding combines title + body so retrieval can match on either.

        ``conn``: when supplied, reuse that connection for an outer atomic
        write. Default ``None`` preserves the original "borrow from the
        pool" behavior so existing callers are unaffected.
        """
        self._validate_memory_type(memory_type)
        self._validate_source(source)

        embed_text = f"{title}\n\n{body}".strip()
        emb_str = await self._embed(
            embed_text,
            input_type="document",
            user_id=user_id,
        )

        async with self._conn_or_borrow(conn) as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO rag_memory_curated (
                    user_id, memory_type, title, body, embedding,
                    source, source_session_id, confidence
                )
                VALUES ($1, $2, $3, $4, $5::vector,
                        $6, $7, $8)
                RETURNING id, user_id, memory_type, title, body, source,
                          source_session_id, confidence, superseded_by,
                          last_referenced_at, created_at, updated_at
                """,
                user_id,
                memory_type,
                title,
                body,
                emb_str,
                source,
                source_session_id,
                confidence,
            )

        memory = self._row_to_model(row)
        logger.info(
            "curated_memory_written",
            user_id=user_id,
            memory_type=memory_type,
            id=str(memory.id),
            source=source,
            has_embedding=emb_str is not None,
        )
        return memory

    async def supersede(
        self,
        *,
        user_id: str,
        old_id: UUID,
        new_title: str,
        new_body: str,
        source: str,
        confidence: float = 0.8,
        conn: asyncpg.Connection | None = None,
    ) -> CuratedMemory:
        """Write a new memory and chain ``old_id.superseded_by`` to it.

        Both writes execute in a transaction so a partial supersedence
        cannot leave the chain dangling. The old row's ``memory_type`` is
        copied onto the new row — supersedence within a type only.

        ``conn``: when supplied, runs both statements on the caller's
        connection without opening a nested ``BEGIN`` (the caller's
        outer ``transaction()`` already provides atomicity). When
        ``None``, behavior is unchanged: borrow + own ``transaction()``.
        """
        self._validate_source(source)

        if conn is not None:
            return await self._supersede_inline(
                conn=conn,
                user_id=user_id,
                old_id=old_id,
                new_title=new_title,
                new_body=new_body,
                source=source,
                confidence=confidence,
            )

        async with self._connection() as conn:
            async with conn.transaction():
                old_row = await conn.fetchrow(
                    """
                    SELECT memory_type, source_session_id
                    FROM rag_memory_curated
                    WHERE id = $1
                      AND user_id = $2
                      AND superseded_by IS NULL
                    FOR UPDATE
                    """,
                    old_id,
                    user_id,
                )
                if old_row is None:
                    raise LookupError(
                        f"active curated memory {old_id} not found for user "
                        f"{user_id!r}"
                    )

                memory_type = old_row["memory_type"]
                self._validate_memory_type(memory_type)

                emb_text = f"{new_title}\n\n{new_body}".strip()
                emb_str = await self._embed(
                    emb_text,
                    input_type="document",
                    user_id=user_id,
                )

                new_row = await conn.fetchrow(
                    """
                    INSERT INTO rag_memory_curated (
                        user_id, memory_type, title, body, embedding,
                        source, source_session_id, confidence
                    )
                    VALUES ($1, $2, $3, $4, $5::vector,
                            $6, $7, $8)
                    RETURNING id, user_id, memory_type, title, body, source,
                              source_session_id, confidence, superseded_by,
                              last_referenced_at, created_at, updated_at
                    """,
                    user_id,
                    memory_type,
                    new_title,
                    new_body,
                    emb_str,
                    source,
                    old_row["source_session_id"],
                    confidence,
                )

                await conn.execute(
                    """
                    UPDATE rag_memory_curated
                    SET superseded_by = $1, updated_at = NOW()
                    WHERE id = $2 AND user_id = $3
                    """,
                    new_row["id"],
                    old_id,
                    user_id,
                )

        memory = self._row_to_model(new_row)
        logger.info(
            "curated_memory_superseded",
            user_id=user_id,
            old_id=str(old_id),
            new_id=str(memory.id),
            memory_type=memory.memory_type,
        )
        return memory

    async def _supersede_inline(
        self,
        *,
        conn: asyncpg.Connection,
        user_id: str,
        old_id: UUID,
        new_title: str,
        new_body: str,
        source: str,
        confidence: float,
    ) -> CuratedMemory:
        """Same body as ``supersede`` but assumes the caller already
        opened a transaction on ``conn``.
        """
        old_row = await conn.fetchrow(
            """
            SELECT memory_type, source_session_id
            FROM rag_memory_curated
            WHERE id = $1
              AND user_id = $2
              AND superseded_by IS NULL
            FOR UPDATE
            """,
            old_id,
            user_id,
        )
        if old_row is None:
            raise LookupError(
                f"active curated memory {old_id} not found for user {user_id!r}"
            )

        memory_type = old_row["memory_type"]
        self._validate_memory_type(memory_type)

        emb_text = f"{new_title}\n\n{new_body}".strip()
        emb_str = await self._embed(
            emb_text,
            input_type="document",
            user_id=user_id,
        )

        new_row = await conn.fetchrow(
            """
            INSERT INTO rag_memory_curated (
                user_id, memory_type, title, body, embedding,
                source, source_session_id, confidence
            )
            VALUES ($1, $2, $3, $4, $5::vector,
                    $6, $7, $8)
            RETURNING id, user_id, memory_type, title, body, source,
                      source_session_id, confidence, superseded_by,
                      last_referenced_at, created_at, updated_at
            """,
            user_id,
            memory_type,
            new_title,
            new_body,
            emb_str,
            source,
            old_row["source_session_id"],
            confidence,
        )

        await conn.execute(
            """
            UPDATE rag_memory_curated
            SET superseded_by = $1, updated_at = NOW()
            WHERE id = $2 AND user_id = $3
            """,
            new_row["id"],
            old_id,
            user_id,
        )

        memory = self._row_to_model(new_row)
        logger.info(
            "curated_memory_superseded",
            user_id=user_id,
            old_id=str(old_id),
            new_id=str(memory.id),
            memory_type=memory.memory_type,
            inline=True,
        )
        return memory

    async def delete(
        self,
        *,
        user_id: str,
        memory_id: UUID,
        conn: asyncpg.Connection | None = None,
    ) -> bool:
        """Hard-delete a curated memory. Returns True when a row was removed.

        Any row that was superseded *to* this id has its pointer set to
        NULL by the FK ``ON DELETE SET NULL`` clause — the chain stays
        traversable from the surviving end.
        """
        async with self._conn_or_borrow(conn) as conn:
            result = await conn.execute(
                """
                DELETE FROM rag_memory_curated
                WHERE id = $1 AND user_id = $2
                """,
                memory_id,
                user_id,
            )
        deleted = int(result.split()[-1]) > 0
        if deleted:
            logger.info(
                "curated_memory_deleted",
                user_id=user_id,
                id=str(memory_id),
            )
        return deleted

    # ------------------------------------------------------------------
    # Read path
    # ------------------------------------------------------------------

    async def list_for_user(
        self,
        *,
        user_id: str,
        memory_type: str | None = None,
        limit: int = 50,
        conn: asyncpg.Connection | None = None,
    ) -> list[CuratedMemory]:
        """List active (non-superseded) memories for ``user_id``.

        Optionally filtered by type. Ordered by ``updated_at DESC`` so the
        manifest reflects the freshest state first — matches CC's mtime
        ordering for ``findRelevantMemories``.
        """
        if memory_type is not None:
            self._validate_memory_type(memory_type)

        async with self._conn_or_borrow(conn) as conn:
            if memory_type is None:
                rows = await conn.fetch(
                    """
                    SELECT id, user_id, memory_type, title, body, source,
                           source_session_id, confidence, superseded_by,
                           last_referenced_at, created_at, updated_at
                    FROM rag_memory_curated
                    WHERE user_id = $1 AND superseded_by IS NULL
                    ORDER BY updated_at DESC
                    LIMIT $2
                    """,
                    user_id,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT id, user_id, memory_type, title, body, source,
                           source_session_id, confidence, superseded_by,
                           last_referenced_at, created_at, updated_at
                    FROM rag_memory_curated
                    WHERE user_id = $1
                      AND memory_type = $2
                      AND superseded_by IS NULL
                    ORDER BY updated_at DESC
                    LIMIT $3
                    """,
                    user_id,
                    memory_type,
                    limit,
                )

        return [self._row_to_model(row) for row in rows]

    async def fetch_by_ids(
        self,
        *,
        user_id: str,
        ids: Iterable[UUID],
        conn: asyncpg.Connection | None = None,
    ) -> list[CuratedMemory]:
        """Fetch specific memories by id (for LLM-driven manifest selection
        in PR3). Always scoped by ``user_id`` to avoid cross-user reads
        even with a leaked id."""
        id_list = [i for i in ids]
        if not id_list:
            return []

        async with self._conn_or_borrow(conn) as conn:
            rows = await conn.fetch(
                """
                SELECT id, user_id, memory_type, title, body, source,
                       source_session_id, confidence, superseded_by,
                       last_referenced_at, created_at, updated_at
                FROM rag_memory_curated
                WHERE user_id = $1 AND id = ANY($2::uuid[])
                """,
                user_id,
                id_list,
            )

        return [self._row_to_model(row) for row in rows]

    async def retrieve_similar(
        self,
        *,
        user_id: str,
        query_text: str,
        k: int = 5,
        memory_type: str | None = None,
    ) -> list[CuratedMemory]:
        """Top-k cosine-similarity search against active rows.

        Returns an empty list when no embedder is configured rather than
        raising — keeps the read path safe in dev environments without
        Voyage credentials.
        """
        if memory_type is not None:
            self._validate_memory_type(memory_type)

        emb_str = await self._embed(
            query_text,
            input_type="query",
            user_id=user_id,
        )
        if emb_str is None:
            return []

        async with self._connection() as conn:
            if memory_type is None:
                rows = await conn.fetch(
                    """
                    SELECT id, user_id, memory_type, title, body, source,
                           source_session_id, confidence, superseded_by,
                           last_referenced_at, created_at, updated_at
                    FROM rag_memory_curated
                    WHERE user_id = $1
                      AND superseded_by IS NULL
                      AND embedding IS NOT NULL
                    ORDER BY embedding <=> $2::vector
                    LIMIT $3
                    """,
                    user_id,
                    emb_str,
                    k,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT id, user_id, memory_type, title, body, source,
                           source_session_id, confidence, superseded_by,
                           last_referenced_at, created_at, updated_at
                    FROM rag_memory_curated
                    WHERE user_id = $1
                      AND memory_type = $2
                      AND superseded_by IS NULL
                      AND embedding IS NOT NULL
                    ORDER BY embedding <=> $3::vector
                    LIMIT $4
                    """,
                    user_id,
                    memory_type,
                    emb_str,
                    k,
                )

        return [self._row_to_model(row) for row in rows]

    async def touch_referenced(self, ids: Iterable[UUID]) -> None:
        """Bump ``last_referenced_at = NOW()`` for the given ids.

        Called by the retrieval layer after a memory has been surfaced into
        a ``MemoryContext``. This identifies memories that are retrieved but
        never used versus fully forgotten.
        This intentionally leaves ``updated_at`` untouched; ``updated_at`` is
        a content/version timestamp, not a read-receipt timestamp.
        Silent no-op for empty input.
        """
        id_list = [i for i in ids]
        if not id_list:
            return

        async with self._connection() as conn:
            await conn.execute(
                """
                UPDATE rag_memory_curated
                SET last_referenced_at = NOW()
                WHERE id = ANY($1::uuid[])
                """,
                id_list,
            )


__all__ = ["CuratedMemoryService"]
