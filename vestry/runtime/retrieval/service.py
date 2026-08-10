from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Protocol

from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.rag.collections import DEFAULT_COLLECTIONS
from vestry.infrastructure.rag.embeddings import voyage_embedding_request_scope
from vestry.infrastructure.rag.models import KnowledgeEntry, MemoryContext
from vestry.logging import get_logger
from vestry.runtime import RetrievalItem
from vestry.runtime.json_types import thaw_json_object
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.models import (
    RetrievalOutcome,
    RetrievalRecord,
    TurnExecutionContext,
)

from .provenance import (
    build_provenance_map,
    curated_memory_to_retrieved_item,
    dream_profile_document_to_retrieved_item,
    interaction_to_retrieved_item,
    knowledge_entry_to_retrieved_item,
    memory_entity_to_retrieved_item,
    rag_documents_to_retrieved_items,
    session_digest_to_retrieved_item,
    to_selected_context_item,
)
from .types import (
    RetrievalRequest,
    RetrievalServiceResult,
    RetrievalState,
    RetrievedItem,
    SelectedContext,
    SourceRetrievalResult,
    SourceRetrievalSummary,
)

logger = get_logger(__name__)


class MemoryRetrievalBackend(Protocol):
    async def retrieve_context(
        self,
        session_id: str,
        query: str,
        session_limit: int = 5,
        similar_limit: int = 3,
        similarity_threshold: float = 0.5,
        *,
        user_id: str | None = None,
    ) -> MemoryContext: ...


class KnowledgeRetrievalBackend(Protocol):
    async def search(
        self,
        query: str,
        category: str | None = None,
        source: str | None = None,
        tags: list[str] | None = None,
        k: int = 4,
    ) -> list[KnowledgeEntry]: ...


class RagQueryBackend(Protocol):
    async def query(
        self,
        collection_name: str,
        query_text: str,
        n_results: int = 6,
        filter_dict: dict[str, Any] | None = None,
        owner_user_id: str | None = None,
    ) -> list[dict[str, Any]]: ...


class RetrievalQueryRewriter(Protocol):
    async def rewrite(
        self,
        request: RetrievalRequest,
    ) -> RetrievalRequest: ...


class RetrievalReranker(Protocol):
    async def rerank(
        self,
        items: Sequence[RetrievedItem],
        *,
        request: RetrievalRequest,
    ) -> tuple[RetrievedItem, ...]: ...


class NoOpRetrievalQueryRewriter:
    async def rewrite(
        self,
        request: RetrievalRequest,
    ) -> RetrievalRequest:
        return request


class NoOpRetrievalReranker:
    async def rerank(
        self,
        items: Sequence[RetrievedItem],
        *,
        request: RetrievalRequest,
    ) -> tuple[RetrievedItem, ...]:
        del request
        return tuple(items)


class InterleavingRetrievalReranker:
    async def rerank(
        self,
        items: Sequence[RetrievedItem],
        *,
        request: RetrievalRequest,
    ) -> tuple[RetrievedItem, ...]:
        del request
        if not items:
            return ()

        def _score(item: RetrievedItem) -> float:
            return item.score if item.score is not None else -1.0

        grouped: dict[str, list[RetrievedItem]] = {}
        for item in items:
            grouped.setdefault(item.source, []).append(item)

        for group_items in grouped.values():
            group_items.sort(
                key=lambda item: (
                    -_score(item),
                    item.item_id,
                    item.provenance.provenance_id,
                )
            )

        source_order = sorted(
            grouped,
            key=lambda source: (
                -_score(grouped[source][0]),
                source,
            ),
        )

        interleaved: list[RetrievedItem] = []
        round_index = 0
        while True:
            added_in_round = False
            for source in source_order:
                source_items = grouped[source]
                if round_index >= len(source_items):
                    continue
                interleaved.append(source_items[round_index])
                added_in_round = True
            if not added_in_round:
                break
            round_index += 1

        return tuple(interleaved)


class ContextRetrievalService:
    def __init__(
        self,
        *,
        memory_service: MemoryRetrievalBackend | None = None,
        knowledge_store: KnowledgeRetrievalBackend | None = None,
        rag_store: RagQueryBackend | None = None,
        query_rewriter: RetrievalQueryRewriter | None = None,
        reranker: RetrievalReranker | None = None,
        perf_counter: Callable[[], float] | None = None,
    ) -> None:
        self.memory_service = memory_service
        self.knowledge_store = knowledge_store
        self.rag_store = rag_store
        self._query_rewriter = query_rewriter or NoOpRetrievalQueryRewriter()
        self._reranker = reranker or InterleavingRetrievalReranker()
        self._perf_counter = perf_counter or time.perf_counter

    async def __call__(
        self,
        context: TurnExecutionContext,
    ) -> RetrievalOutcome:
        snapshot = TurnContextSnapshot.from_turn_request(context.request)
        request = RetrievalRequest(
            query={
                "text": context.request.query,
                "session_id": snapshot.retrieval_session_id(),
                "user_id": snapshot.user_id,
            },
            memory={"session_limit": 0},
        )
        override = snapshot.extra_metadata.get("retrieval_request")
        if override is not None:
            if not isinstance(override, Mapping):
                raise TypeError(
                    "retrieval_request metadata override must be a JSON object"
                )
            merged = self._deep_merge(
                request.model_dump(mode="json", exclude_none=True),
                thaw_json_object(override),
            )
            request = RetrievalRequest.model_validate(merged)
        request = self._without_session_history(request)
        request = self._without_session_history(
            await self._query_rewriter.rewrite(request)
        )
        retrieval_result = await self.retrieve(request)
        retrieval_state = self._build_state(retrieval_result)
        retrieval_records = tuple(
            self._to_retrieval_record(source_result)
            for source_result in retrieval_result.source_results
        )

        return RetrievalOutcome(
            request=request,
            state=retrieval_state,
            records=retrieval_records,
            duration_ms=retrieval_result.duration_ms,
        )

    async def retrieve(
        self,
        request: RetrievalRequest,
    ) -> RetrievalServiceResult:
        started_at = self._perf_counter()
        async with voyage_embedding_request_scope():
            retrieval_results = await asyncio.gather(
                self._retrieve_optional_source(
                    "memory",
                    lambda: self._retrieve_memory(request),
                ),
                self._retrieve_optional_source(
                    "knowledge",
                    lambda: self._retrieve_knowledge(request),
                ),
                self._retrieve_optional_source(
                    "success_cases",
                    lambda: self._retrieve_rag_collection(
                        request,
                        source="success_cases",
                        collection_name=DEFAULT_COLLECTIONS.success_cases,
                    ),
                ),
                self._retrieve_optional_source(
                    "domain_knowledge",
                    lambda: self._retrieve_rag_collection(
                        request,
                        source="domain_knowledge",
                        collection_name=DEFAULT_COLLECTIONS.domain_knowledge,
                    ),
                ),
            )
        source_results = [result for result in retrieval_results if result is not None]

        retrieved_items = tuple(
            item for source_result in source_results for item in source_result.items
        )
        reranked_items = await self._reranker.rerank(retrieved_items, request=request)
        selected_items = (
            tuple(reranked_items[: request.max_selected_items])
            if request.max_selected_items > 0
            else ()
        )
        selected_context = self._build_selected_context(
            request=request,
            selected_items=selected_items,
        )
        duration_ms = max(0, int((self._perf_counter() - started_at) * 1000))

        return RetrievalServiceResult(
            request=request,
            source_results=tuple(source_results),
            selected_context=selected_context,
            duration_ms=duration_ms,
        )

    async def _retrieve_optional_source(
        self,
        source: str,
        operation: Callable[[], Awaitable[SourceRetrievalResult | None]],
    ) -> SourceRetrievalResult | None:
        try:
            return await operation()
        except Exception as exc:
            logger.warning(
                "context_retrieval_source_unavailable",
                source=source,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            return None

    async def _retrieve_memory(
        self,
        request: RetrievalRequest,
    ) -> SourceRetrievalResult | None:
        if not request.enabled_sources.memory:
            return None
        session_id = request.query.session_id
        if session_id is None:
            return None
        if self.memory_service is None:
            raise RuntimeError(
                "Memory retrieval is enabled but no memory_service is configured"
            )

        started_at = self._perf_counter()
        memory_context = await self.memory_service.retrieve_context(
            session_id,
            request.query.text,
            session_limit=request.memory.session_limit,
            similar_limit=request.memory.similar_limit,
            similarity_threshold=request.memory.similarity_threshold,
            user_id=request.query.user_id,
        )
        items: list[RetrievedItem] = []
        for row in memory_context.curated_memories:
            items.append(curated_memory_to_retrieved_item(row))
        if memory_context.dream_profile_markdown:
            items.append(
                dream_profile_document_to_retrieved_item(
                    title=memory_context.dream_profile_title or "Dream profile",
                    content_markdown=memory_context.dream_profile_markdown,
                )
            )
        items.extend(
            interaction_to_retrieved_item(
                interaction,
                item_kind="session_interaction",
            )
            for interaction in memory_context.session_interactions
        )
        items.extend(
            interaction_to_retrieved_item(
                interaction,
                item_kind="similar_interaction",
            )
            for interaction in memory_context.similar_interactions
        )
        items.extend(
            session_digest_to_retrieved_item(digest)
            for digest in memory_context.session_digests
        )
        items.extend(
            memory_entity_to_retrieved_item(entity)
            for entity in memory_context.known_entities
        )
        duration_ms = max(0, int((self._perf_counter() - started_at) * 1000))

        return SourceRetrievalResult(
            source="memory",
            query=request.query.text,
            items=tuple(items),
            duration_ms=duration_ms,
        )

    async def _retrieve_knowledge(
        self,
        request: RetrievalRequest,
    ) -> SourceRetrievalResult | None:
        if not request.enabled_sources.knowledge:
            return None
        if request.knowledge.k == 0:
            return None
        if self.knowledge_store is None:
            raise RuntimeError(
                "Knowledge retrieval is enabled but no knowledge_store is configured"
            )

        started_at = self._perf_counter()
        results = await self.knowledge_store.search(
            request.query.text,
            category=request.knowledge.category,
            source=request.knowledge.source,
            tags=list(request.knowledge.tags) or None,
            k=request.knowledge.k,
        )
        duration_ms = max(0, int((self._perf_counter() - started_at) * 1000))

        return SourceRetrievalResult(
            source="knowledge",
            query=request.query.text,
            items=tuple(knowledge_entry_to_retrieved_item(entry) for entry in results),
            duration_ms=duration_ms,
        )

    async def _retrieve_rag_collection(
        self,
        request: RetrievalRequest,
        *,
        source: str,
        collection_name: str,
    ) -> SourceRetrievalResult | None:
        if source == "success_cases":
            enabled = request.enabled_sources.success_cases
            config = request.success_cases
        else:
            enabled = request.enabled_sources.domain_knowledge
            config = request.domain_knowledge

        if not enabled:
            return None
        if config.n_results == 0:
            return None
        if self.rag_store is None:
            raise RuntimeError(
                f"{source} retrieval is enabled but no rag_store is configured"
            )

        started_at = self._perf_counter()
        with ai_usage_scope(
            user_id=request.query.user_id,
            scenario="voyage_embedding",
        ):
            rows = await self.rag_store.query(
                collection_name,
                request.query.text,
                n_results=config.n_results,
                filter_dict=dict(config.filter_dict) or None,
                owner_user_id=(
                    request.query.user_id if source == "success_cases" else None
                ),
            )
        duration_ms = max(0, int((self._perf_counter() - started_at) * 1000))

        return SourceRetrievalResult(
            source=source,  # type: ignore[arg-type]
            query=request.query.text,
            items=rag_documents_to_retrieved_items(
                rows,
                source=source,  # type: ignore[arg-type]
            ),
            duration_ms=duration_ms,
        )

    @staticmethod
    def _without_session_history(request: RetrievalRequest) -> RetrievalRequest:
        """Keep the canonical event transcript as the sole session-history owner."""

        return request.model_copy(
            update={"memory": request.memory.model_copy(update={"session_limit": 0})}
        )

    @staticmethod
    def _deep_merge(
        base: dict[str, Any],
        override: Mapping[str, Any],
    ) -> dict[str, Any]:
        merged = dict(base)
        for key, value in override.items():
            current = merged.get(key)
            if isinstance(current, dict) and isinstance(value, Mapping):
                merged[key] = ContextRetrievalService._deep_merge(current, value)
                continue
            merged[key] = value
        return merged

    @staticmethod
    def _build_selected_context(
        *,
        request: RetrievalRequest,
        selected_items: Sequence[RetrievedItem],
    ) -> SelectedContext:
        ordered_sources: list[str] = []
        source_counts: dict[str, int] = {}
        for item in selected_items:
            if item.source not in ordered_sources:
                ordered_sources.append(item.source)
            source_counts[item.source] = source_counts.get(item.source, 0) + 1
        return SelectedContext(
            query=request.query.text,
            sources=tuple(ordered_sources),
            items=tuple(to_selected_context_item(item) for item in selected_items),
            source_counts=source_counts,
            provenance_map=build_provenance_map(selected_items),
        )

    @staticmethod
    def _build_state(result: RetrievalServiceResult) -> RetrievalState:
        source_summaries = tuple(
            SourceRetrievalSummary(
                source=source_result.source,
                query=source_result.query,
                item_count=len(source_result.items),
                item_ids=tuple(item.item_id for item in source_result.items),
                duration_ms=source_result.duration_ms,
            )
            for source_result in result.source_results
        )
        retrieved_item_count = sum(
            len(source_result.items) for source_result in result.source_results
        )
        return RetrievalState(
            selected_context=result.selected_context,
            source_results=source_summaries,
            retrieved_item_count=retrieved_item_count,
            selected_item_count=len(result.selected_context.items),
            duration_ms=result.duration_ms,
        )

    @staticmethod
    def _to_retrieval_record(source_result: SourceRetrievalResult) -> RetrievalRecord:
        return RetrievalRecord(
            source=source_result.source,
            query=source_result.query,
            items=tuple(
                RetrievalItem(
                    provenance=item.provenance,
                    score=item.score,
                )
                for item in source_result.items
            ),
            duration_ms=source_result.duration_ms,
        )


__all__ = [
    "ContextRetrievalService",
    "InterleavingRetrievalReranker",
    "NoOpRetrievalQueryRewriter",
    "NoOpRetrievalReranker",
    "RetrievalQueryRewriter",
    "RetrievalReranker",
]
