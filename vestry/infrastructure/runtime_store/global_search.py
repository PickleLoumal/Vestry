"""Global search over original chats and the actor's current knowledge wiki."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.memories import wiki

_RUNTIME_GLOBAL_SEARCH_SQL = r"""
WITH needle AS (
    SELECT
        lower(btrim($1)) AS query,
        CASE
            WHEN btrim($1) = '' THEN NULL
            ELSE websearch_to_tsquery('simple', btrim($1))
        END AS tsquery
),
candidates AS (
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


class RuntimeGlobalSearchRepository:
    """Read chats from PostgreSQL and current topics from their Markdown owner."""

    def __init__(
        self, runtime: RuntimeStore, *, user_id: str, knowledge_root: Path
    ) -> None:
        self._runtime = runtime
        self._user_id = user_id
        self._knowledge_root = knowledge_root

    def _search_knowledge(self, query: str, limit: int) -> list[dict[str, Any]]:
        needle = query.strip().casefold()
        terms = needle.split()
        items = []
        for page in wiki.pages(self._knowledge_root):
            names = [name.casefold() for name in [page.title, *page.aliases]]
            searchable = " ".join([*names, page.summary, page.body]).casefold()
            if not all(term in searchable for term in terms):
                continue
            score = (
                0
                if not needle
                else 4
                if needle in names
                else 3
                if any(name.startswith(needle) for name in names)
                else 2
                if all(term in " ".join(names) for term in terms)
                else 1
            )
            items.append(
                {
                    "entity": "memory",
                    "id": page.id,
                    "title": page.title,
                    "subtitle": page.summary,
                    "updated_at": page.updated_at,
                    "score": score,
                }
            )
        items.sort(
            key=lambda item: (item["score"], item["updated_at"], item["id"]),
            reverse=True,
        )
        return items[:limit]

    async def search(
        self,
        query: str,
        *,
        limit_per_entity: int,
    ) -> list[dict[str, Any]]:
        async with self._runtime._connection() as connection:
            rows = await connection.fetch(
                _RUNTIME_GLOBAL_SEARCH_SQL,
                query,
                self._user_id,
                limit_per_entity,
            )
        chat_session_ids = [
            str(row["id"]) for row in rows if str(row["entity"]) == "chat_session"
        ]
        visible_session_titles = (
            await self._runtime.get_session_titles_for_ids(
                chat_session_ids,
                user_id=self._user_id,
            )
            if chat_session_ids
            else {}
        )
        items = [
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
        items.extend(
            await asyncio.to_thread(self._search_knowledge, query, limit_per_entity)
        )
        return items
