"""One application boundary for Vestry's cross-domain global search."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, Protocol

from vestry.logging import get_logger

logger = get_logger(__name__)

GLOBAL_SEARCH_ENTITY_ORDER = (
    "chat_session",
    "transaction",
    "account",
    "goal",
    "subscription",
    "installment",
    "memory",
    "dream",
)


class SearchRepository(Protocol):
    async def search(
        self,
        query: str,
        *,
        limit_per_entity: int,
    ) -> list[dict[str, Any]]: ...


class GlobalSearchService:
    """Fan out to the two physical stores and return one stable response."""

    def __init__(
        self,
        *,
        ledger_repository: SearchRepository,
        memory_repository: SearchRepository | None,
    ) -> None:
        self._ledger_repository = ledger_repository
        self._memory_repository = memory_repository

    async def search(
        self,
        query: str,
        *,
        limit_per_entity: int,
    ) -> dict[str, Any]:
        tasks = [
            asyncio.create_task(
                self._ledger_repository.search(
                    query,
                    limit_per_entity=limit_per_entity,
                )
            )
        ]
        if self._memory_repository is not None:
            tasks.append(
                asyncio.create_task(
                    self._memory_repository.search(
                        query,
                        limit_per_entity=limit_per_entity,
                    )
                )
            )

        results = await asyncio.gather(*tasks, return_exceptions=True)
        ledger_result = results[0]
        if isinstance(ledger_result, BaseException):
            raise ledger_result

        items = list(ledger_result)
        unavailable_entities: list[str] = []
        if self._memory_repository is None:
            unavailable_entities.extend(("chat_session", "memory", "dream"))
        elif len(results) > 1:
            memory_result = results[1]
            if isinstance(memory_result, BaseException):
                unavailable_entities.extend(("chat_session", "memory", "dream"))
                logger.warning(
                    "global_search_memory_unavailable",
                    error=str(memory_result),
                )
            else:
                items.extend(memory_result)

        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in items:
            grouped[str(item["entity"])].append(item)

        return {
            "query": query,
            "groups": [
                {"entity": entity, "items": grouped[entity]}
                for entity in GLOBAL_SEARCH_ENTITY_ORDER
                if grouped[entity]
            ],
            "unavailable_entities": unavailable_entities,
        }
