"""PostgreSQL global-search adapter for conversation and memory data."""

from __future__ import annotations

from typing import Any

from vestry.infrastructure.rag.memory import MemoryService

_RAG_GLOBAL_SEARCH_SQL = r"""
WITH needle AS (
    SELECT
        lower(btrim($1)) AS query,
        CASE
            WHEN btrim($1) = '' THEN NULL
            ELSE websearch_to_tsquery('simple', btrim($1))
        END AS tsquery
),
chat_candidates AS (
    SELECT
        'chat_session'::text AS entity,
        session.session_id AS id,
        session.title,
        NULL::text AS subtitle,
        session.title AS searchable,
        session.updated_at AS changed_at
    FROM rag_session_meta AS session
    WHERE session.user_id = $2
      AND session.archived_at IS NULL

    UNION ALL

    SELECT
        'chat_session',
        session.session_id,
        session.title,
        NULL::text,
        concat_ws(
            ' ',
            conversation.query,
            conversation.response_summary,
            conversation.answer_plain_text
        ),
        conversation.created_at
    FROM rag_conversations AS conversation
    JOIN rag_session_meta AS session
      ON session.session_id = conversation.session_id
     AND session.user_id = conversation.user_id
    WHERE conversation.user_id = $2
      AND session.archived_at IS NULL
),
memory_candidates AS (
    SELECT
        'memory'::text AS entity,
        memory.id::text AS id,
        memory.title,
        initcap(replace(memory.memory_type, '_', ' ')) AS subtitle,
        concat_ws(' ', memory.title, memory.body, memory.memory_type) AS searchable,
        memory.updated_at AS changed_at
    FROM rag_memory_curated AS memory
    WHERE memory.user_id = $2
      AND memory.superseded_by IS NULL
),
dream_candidates AS (
    SELECT
        'dream'::text AS entity,
        dream.id::text AS id,
        dream.title,
        'Dream profile'::text AS subtitle,
        concat_ws(' ', dream.title, dream.content_markdown) AS searchable,
        dream.updated_at AS changed_at
    FROM rag_dream_profile_blocks AS dream
    WHERE dream.user_id = $2
),
candidates AS (
    SELECT * FROM chat_candidates
    UNION ALL
    SELECT * FROM memory_candidates
    UNION ALL
    SELECT * FROM dream_candidates
),
scored AS (
    SELECT
        candidates.entity,
        candidates.id,
        coalesce(candidates.title, 'Untitled') AS title,
        candidates.subtitle,
        candidates.changed_at,
        CASE
            WHEN needle.query = '' THEN 0::real
            ELSE greatest(
                ts_rank_cd(
                    to_tsvector('simple', lower(candidates.searchable)),
                    needle.tsquery
                ),
                word_similarity(needle.query, lower(candidates.searchable)),
                similarity(needle.query, lower(candidates.title))
            )
        END AS rank
    FROM candidates
    CROSS JOIN needle
    WHERE
        needle.query = ''
        OR to_tsvector('simple', lower(candidates.searchable)) @@ needle.tsquery
        OR lower(candidates.searchable) LIKE
            '%' || replace(
                replace(replace(needle.query, '\', '\\'), '%', '\%'),
                '_',
                '\_'
            ) || '%' ESCAPE '\'
        OR (
            char_length(needle.query) >= 3
            AND (
                lower(candidates.title) % needle.query
                OR needle.query <% lower(candidates.searchable)
            )
        )
),
deduplicated AS (
    SELECT
        scored.*,
        row_number() OVER (
            PARTITION BY scored.entity, scored.id
            ORDER BY scored.rank DESC, scored.changed_at DESC
        ) AS match_rank
    FROM scored
),
ranked AS (
    SELECT
        deduplicated.*,
        row_number() OVER (
            PARTITION BY deduplicated.entity
            ORDER BY
                deduplicated.rank DESC,
                deduplicated.changed_at DESC,
                deduplicated.id
        ) AS entity_rank
    FROM deduplicated
    WHERE deduplicated.match_rank = 1
)
SELECT entity, id, title, subtitle, changed_at, rank
FROM ranked
WHERE entity_rank <= $3
ORDER BY rank DESC, changed_at DESC, id
"""


class RagGlobalSearchRepository:
    """Search RAG-owned entities without exposing embeddings or reasoning."""

    def __init__(self, memory_service: MemoryService, *, user_id: str) -> None:
        self._memory_service = memory_service
        self._user_id = user_id

    async def search(
        self,
        query: str,
        *,
        limit_per_entity: int,
    ) -> list[dict[str, Any]]:
        async with self._memory_service._connection() as connection:
            rows = await connection.fetch(
                _RAG_GLOBAL_SEARCH_SQL,
                query,
                self._user_id,
                limit_per_entity,
            )
        chat_session_ids = [
            str(row["id"]) for row in rows if str(row["entity"]) == "chat_session"
        ]
        visible_session_titles = (
            await self._memory_service.get_session_titles_for_ids(
                chat_session_ids,
                user_id=self._user_id,
            )
            if chat_session_ids
            else {}
        )
        return [
            {
                "entity": str(row["entity"]),
                "id": str(row["id"]),
                "title": visible_session_titles.get(
                    str(row["id"]),
                    str(row["title"]),
                ),
                "subtitle": str(row["subtitle"] or "") or None,
                "updated_at": row["changed_at"],
                "score": float(row["rank"] or 0),
            }
            for row in rows
        ]
