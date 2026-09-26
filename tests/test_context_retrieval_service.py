from __future__ import annotations

import asyncio
import json
import uuid

import pytest

from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.infrastructure.rag.models import (
    CuratedMemory,
    Interaction,
    KnowledgeEntry,
    MemoryContext,
    MemoryEntity,
)
from vestry.runtime.contracts import RetrievalEvent
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import TurnExecutionContext, TurnRequest
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime.retrieval import (
    ContextRetrievalService,
    EnabledRetrievalSources,
    NoOpRetrievalReranker,
    ProvenanceMap,
    ProvenanceMappingEntry,
    RetrievalQuery,
    RetrievalRequest,
)
from vestry.runtime.retrieval.provenance import (
    knowledge_entry_to_retrieved_item,
    rag_document_to_retrieved_item,
    to_selected_context_item,
)


class _DummyClient:
    enabled = True

    async def close(self) -> None:
        return None

    async def create(self, **_kwargs: object) -> dict[str, object]:
        return {}


class FakeMemoryService:
    def __init__(self, context: MemoryContext) -> None:
        self.context = context
        self.calls: list[dict[str, object]] = []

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
        self.calls.append(
            {
                "session_id": session_id,
                "query": query,
                "session_limit": session_limit,
                "similar_limit": similar_limit,
                "similarity_threshold": similarity_threshold,
                "user_id": user_id,
            }
        )
        return self.context


class FakeKnowledgeStore:
    def __init__(self, results: list[KnowledgeEntry]) -> None:
        self.results = results
        self.calls: list[dict[str, object]] = []

    async def search(
        self,
        query: str,
        category: str | None = None,
        source: str | None = None,
        tags: list[str] | None = None,
        k: int = 4,
    ) -> list[KnowledgeEntry]:
        self.calls.append(
            {
                "query": query,
                "category": category,
                "source": source,
                "tags": list(tags or []),
                "k": k,
            }
        )
        return self.results


class FakeRagStore:
    def __init__(
        self, results_by_collection: dict[str, list[dict[str, object]]]
    ) -> None:
        self.results_by_collection = results_by_collection
        self.calls: list[dict[str, object]] = []

    async def query(
        self,
        collection_name: str,
        query_text: str,
        n_results: int = 6,
        filter_dict: dict[str, object] | None = None,
        owner_user_id: str | None = None,
    ) -> list[dict[str, object]]:
        self.calls.append(
            {
                "collection_name": collection_name,
                "query_text": query_text,
                "n_results": n_results,
                "filter_dict": filter_dict or {},
                "owner_user_id": owner_user_id,
            }
        )
        return self.results_by_collection.get(collection_name, [])


class FanoutBarrier:
    def __init__(self, expected: int) -> None:
        self.expected = expected
        self.started: list[str] = []
        self._ready = asyncio.Event()

    async def wait_for_all(self, label: str) -> None:
        self.started.append(label)
        if len(self.started) >= self.expected:
            self._ready.set()
        await asyncio.wait_for(self._ready.wait(), timeout=0.2)


class BarrierMemoryService:
    def __init__(self, barrier: FanoutBarrier) -> None:
        self.barrier = barrier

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
        del (
            session_id,
            query,
            session_limit,
            similar_limit,
            similarity_threshold,
            user_id,
        )
        await self.barrier.wait_for_all("memory")
        return MemoryContext()


class BarrierKnowledgeStore:
    def __init__(self, barrier: FanoutBarrier) -> None:
        self.barrier = barrier

    async def search(
        self,
        query: str,
        category: str | None = None,
        source: str | None = None,
        tags: list[str] | None = None,
        k: int = 4,
    ) -> list[KnowledgeEntry]:
        del query, category, source, tags, k
        await self.barrier.wait_for_all("knowledge")
        return []


class BarrierRagStore:
    def __init__(self, barrier: FanoutBarrier) -> None:
        self.barrier = barrier

    async def query(
        self,
        collection_name: str,
        query_text: str,
        n_results: int = 6,
        filter_dict: dict[str, object] | None = None,
        owner_user_id: str | None = None,
    ) -> list[dict[str, object]]:
        del query_text, n_results, filter_dict, owner_user_id
        await self.barrier.wait_for_all(collection_name)
        return []


def _resolved_provider() -> ResolvedProvider:
    return ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=_DummyClient(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=False,
            supports_reasoning_encryption=True,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )


def _turn_context(
    *,
    retrieval_request: dict[str, object] | None = None,
    user_id: str | None = None,
) -> TurnExecutionContext:
    metadata: dict[str, object] = {}
    if retrieval_request is not None:
        metadata["retrieval_request"] = retrieval_request
    if user_id is not None:
        metadata["user_id"] = user_id

    request = TurnRequest(
        run_id="run_retrieval_service",
        query="default query should be overridden",
        provider=ProviderName.XAI,
        session_id="thread_default",
        metadata=metadata,
    )
    return TurnExecutionContext(
        request=request,
        provider=_resolved_provider(),
        emitter=RunEventEmitter(run_id=request.run_id),
    )


def _build_memory_context() -> MemoryContext:
    document = AnswerDocument.create(
        document_id="doc-retrieval-history",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="Runway remains above target.",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="graph-retrieval-history",
        run_id="run-retrieval-history",
        session_id="thread_override",
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    return MemoryContext(
        session_interactions=[
            Interaction(
                interaction_id="interaction_1",
                session_id="thread_override",
                query="How is my runway?",
                response_summary="Runway remains above target.",
                document=document,
                attribution=attribution,
                tools_used=["quant_deep_scan"],
                similarity=0.83,
            )
        ],
        known_entities=[
            MemoryEntity(
                id="entity_1",
                entity_name="monthly_burn",
                entity_type="financial_metric",
                entity_value="HKD 18,200",
                source_type="ledger",
                confidence=1.0,
                similarity=0.77,
                metadata={"unit": "HKD"},
            )
        ],
    )


def _build_knowledge_entries() -> list[KnowledgeEntry]:
    return [
        KnowledgeEntry(
            id="knowledge_1",
            category="cfo",
            source="finance_reference",
            title="Runway discipline",
            content="Aim to preserve at least 12 months of runway.",
            tags=["runway", "planning"],
            similarity=0.91,
            metadata={"audience": "founder"},
        )
    ]


def _build_rag_results() -> dict[str, list[dict[str, object]]]:
    return {
        "success_cases": [
            {
                "id": "case_1",
                "document": "Quant deep scan resolved a similar runway question.",
                "metadata": {
                    "tool_name": "quant_deep_scan",
                },
                "similarity": 0.88,
            }
        ],
        "domain_knowledge": [
            {
                "id": "domain_1",
                "document": "Runway is cash divided by monthly burn.",
                "metadata": {"category": "finance"},
                "similarity": 0.74,
            }
        ],
    }


def _build_service() -> ContextRetrievalService:
    return ContextRetrievalService(
        memory_service=FakeMemoryService(_build_memory_context()),
        knowledge_store=FakeKnowledgeStore(_build_knowledge_entries()),
        rag_store=FakeRagStore(_build_rag_results()),
    )


def _build_rag_only_service(
    results_by_collection: dict[str, list[dict[str, object]]],
) -> ContextRetrievalService:
    return ContextRetrievalService(rag_store=FakeRagStore(results_by_collection))


@pytest.mark.asyncio
async def test_context_retrieval_service_fans_out_across_enabled_sources() -> None:
    service = _build_service()
    context = _turn_context(
        retrieval_request={
            "query": {
                "text": "override runway query",
                "session_id": "thread_override",
            },
            "enabled_sources": {
                "memory": True,
                "knowledge": True,
                "success_cases": True,
                "domain_knowledge": True,
            },
            "knowledge": {"tags": ["runway"]},
            "memory": {"session_limit": 9},
            "success_cases": {"n_results": 2},
            "domain_knowledge": {"n_results": 2},
        }
    )

    result = await service(context)

    memory_service = service.memory_service
    knowledge_store = service.knowledge_store
    rag_store = service.rag_store

    assert isinstance(memory_service, FakeMemoryService)
    assert isinstance(knowledge_store, FakeKnowledgeStore)
    assert isinstance(rag_store, FakeRagStore)

    assert memory_service.calls == [
        {
            "session_id": "thread_override",
            "query": "override runway query",
            "session_limit": 0,
            "similar_limit": 3,
            "similarity_threshold": 0.5,
            "user_id": None,
        }
    ]
    assert knowledge_store.calls == [
        {
            "query": "override runway query",
            "category": None,
            "source": None,
            "tags": ["runway"],
            "k": 4,
        }
    ]
    assert rag_store.calls == [
        {
            "collection_name": "success_cases",
            "query_text": "override runway query",
            "n_results": 2,
            "filter_dict": {},
            "owner_user_id": None,
        },
        {
            "collection_name": "domain_knowledge",
            "query_text": "override runway query",
            "n_results": 2,
            "filter_dict": {},
            "owner_user_id": None,
        },
    ]

    assert tuple(record.source for record in result.records) == (
        "memory",
        "knowledge",
        "success_cases",
        "domain_knowledge",
    )
    assert all(record.items for record in result.records)

    success_case_record = next(
        record for record in result.records if record.source == "success_cases"
    )
    event = RetrievalEvent(
        run_id="run_retrieval_service",
        sequence=0,
        source=success_case_record.source,
        query=success_case_record.query,
        items=success_case_record.items,
    )
    assert event.source == "success_cases"

    assert result.request.query.text == "override runway query"
    assert result.request.memory.session_limit == 0
    assert [item.source for item in result.state.selected_context.items] == [
        "knowledge",
        "success_cases",
        "memory",
        "domain_knowledge",
        "memory",
    ]


@pytest.mark.asyncio
async def test_context_retrieval_forwards_request_user_id_to_memory() -> None:
    service = _build_service()
    context = _turn_context(
        retrieval_request={
            "query": {
                "text": "who am i",
                "session_id": "thread_user_scoped",
            },
            "enabled_sources": {"memory": True},
        },
        user_id="user-main",
    )

    await service(context)

    memory_service = service.memory_service
    assert isinstance(memory_service, FakeMemoryService)
    assert memory_service.calls == [
        {
            "session_id": "thread_user_scoped",
            "query": "who am i",
            "session_limit": 0,
            "similar_limit": 3,
            "similarity_threshold": 0.5,
            "user_id": "user-main",
        }
    ]


@pytest.mark.asyncio
async def test_context_retrieval_scopes_success_cases_to_request_user() -> None:
    service = _build_rag_only_service(_build_rag_results())
    request = RetrievalRequest(
        query=RetrievalQuery(
            text="can i afford this trip",
            session_id="thread-user-scoped",
            user_id="demo-user",
        ),
        enabled_sources=EnabledRetrievalSources(
            memory=False,
            knowledge=False,
            success_cases=True,
            domain_knowledge=False,
        ),
    )

    await service.retrieve(request)

    rag_store = service.rag_store
    assert isinstance(rag_store, FakeRagStore)
    assert rag_store.calls == [
        {
            "collection_name": "success_cases",
            "query_text": "can i afford this trip",
            "n_results": 3,
            "filter_dict": {},
            "owner_user_id": "demo-user",
        }
    ]


@pytest.mark.asyncio
async def test_context_retrieval_memory_source_includes_curated_memories() -> None:
    mem_id = uuid.uuid4()
    curated = CuratedMemory(
        id=mem_id,
        user_id="default",
        memory_type="user_profile",
        title="用户 himself",
        body="Born in 2003; uses Chinese in chat.",
        source="user_edit",
        confidence=0.99,
    )
    base_mc = _build_memory_context()
    mc = MemoryContext(
        curated_memories=[curated],
        session_interactions=base_mc.session_interactions,
        similar_interactions=[],
        session_digests=[],
        known_entities=base_mc.known_entities,
    )
    service = ContextRetrievalService(
        memory_service=FakeMemoryService(mc),
        reranker=NoOpRetrievalReranker(),
    )
    request = RetrievalRequest(
        query=RetrievalQuery(text="生日是哪天", session_id="s1"),
        enabled_sources=EnabledRetrievalSources(
            memory=True, knowledge=False, success_cases=False, domain_knowledge=False
        ),
        max_selected_items=20,
    )
    result = await service.retrieve(request)
    memory_bundle = next(s for s in result.source_results if s.source == "memory")
    kinds = [item.item_kind for item in memory_bundle.items]
    assert "curated_memory" in kinds
    curated_item = next(
        i for i in memory_bundle.items if i.item_kind == "curated_memory"
    )
    assert "2003" in (curated_item.content or "")
    assert curated_item.score == 0.99


@pytest.mark.asyncio
async def test_retrieval_provenance_mapping_is_stable_and_source_specific() -> None:
    service = _build_service()
    request = RetrievalRequest(
        query=RetrievalQuery(text="runway context", session_id="thread_override"),
        enabled_sources=EnabledRetrievalSources(domain_knowledge=True),
    )

    first = await service.retrieve(request)
    second = await service.retrieve(request)

    first_map = first.selected_context.provenance_map
    second_map = second.selected_context.provenance_map

    assert first_map.model_dump(mode="json") == second_map.model_dump(mode="json")
    assert set(first_map.keys()) == {
        item.provenance.provenance_id
        for source_result in first.source_results
        for item in source_result.items
    }
    assert all(
        provenance_id.startswith(f"{entry.source}:")
        for provenance_id, entry in first_map.items()
    )
    assert {entry.source for entry in first_map.values()} == {
        "memory",
        "knowledge",
        "success_cases",
        "domain_knowledge",
    }


@pytest.mark.asyncio
async def test_retrieval_outcome_is_json_safe_and_contract_friendly() -> None:
    service = _build_service()
    context = _turn_context(
        retrieval_request={
            "query": {"text": "runway context", "session_id": "thread_override"},
            "enabled_sources": {"domain_knowledge": True},
        }
    )

    result = await service(context)

    payload = result.state.model_dump(mode="json")
    rendered = json.dumps(payload, sort_keys=True)

    assert '"selected_context"' in rendered
    assert payload["retrieved_item_count"] == 5
    assert payload["selected_item_count"] == 5
    assert payload["source_results"][0]["source"] == "memory"


@pytest.mark.asyncio
async def test_idless_rag_rows_have_stable_unique_provenance_ids() -> None:
    service = _build_rag_only_service(
        {
            "success_cases": [
                {
                    "document": "Alpha runway playbook",
                    "metadata": {"tool_name": "quant_alpha"},
                    "similarity": 0.93,
                },
                {
                    "document": "Beta runway playbook",
                    "metadata": {"tool_name": "quant_beta"},
                    "similarity": 0.87,
                },
            ]
        }
    )
    request = RetrievalRequest(
        query=RetrievalQuery(text="runway context"),
        enabled_sources=EnabledRetrievalSources(
            memory=False,
            knowledge=False,
            success_cases=True,
            domain_knowledge=False,
        ),
    )

    first = await service.retrieve(request)
    second = await service.retrieve(request)

    first_items = first.source_results[0].items
    second_items = second.source_results[0].items
    first_item_ids = [item.item_id for item in first_items]
    first_provenance_ids = [item.provenance.provenance_id for item in first_items]

    assert len(first_items) == 2
    assert len(set(first_item_ids)) == 2
    assert len(set(first_provenance_ids)) == 2
    assert all(
        provenance_id.startswith("success_cases:")
        for provenance_id in first_provenance_ids
    )
    assert [item.item_id for item in second_items] == first_item_ids
    assert [
        item.provenance.provenance_id for item in second_items
    ] == first_provenance_ids


@pytest.mark.asyncio
async def test_duplicate_rag_row_ids_do_not_merge_selected_context_provenance() -> None:
    service = _build_rag_only_service(
        {
            "domain_knowledge": [
                {
                    "id": "dup_1",
                    "document": "Liquidity guidance for 12-month runway.",
                    "metadata": {"category": "liquidity"},
                    "similarity": 0.91,
                },
                {
                    "id": "dup_1",
                    "document": "Debt guidance for covenant-sensitive companies.",
                    "metadata": {"category": "debt"},
                    "similarity": 0.82,
                },
            ]
        }
    )
    request = RetrievalRequest(
        query=RetrievalQuery(text="capital structure"),
        enabled_sources=EnabledRetrievalSources(
            memory=False,
            knowledge=False,
            success_cases=False,
            domain_knowledge=True,
        ),
    )

    response = await service.retrieve(request)

    items = response.source_results[0].items
    provenance_ids = [item.provenance.provenance_id for item in items]

    assert len(items) == 2
    assert len({item.item_id for item in items}) == 2
    assert len(set(provenance_ids)) == 2
    assert len(response.selected_context.provenance_map) == 2
    assert set(response.selected_context.provenance_map.keys()) == set(provenance_ids)
    assert {
        entry.source for entry in response.selected_context.provenance_map.values()
    } == {"domain_knowledge"}


@pytest.mark.asyncio
async def test_canonical_metadata_remains_authoritative_over_upstream_metadata() -> (
    None
):
    service = ContextRetrievalService(
        knowledge_store=FakeKnowledgeStore(
            [
                KnowledgeEntry(
                    id="knowledge_override",
                    category="cfo",
                    source="finance_reference",
                    title="Capital discipline",
                    content="Keep a strong runway buffer.",
                    similarity=0.94,
                    metadata={
                        "category": "raw-category",
                        "knowledge_source": "raw-source",
                        "retrieval_source": "raw-retrieval",
                        "item_kind": "raw-kind",
                        "custom_flag": "keep-me",
                    },
                )
            ]
        ),
        rag_store=FakeRagStore(
            {
                "success_cases": [
                    {
                        "id": "case_meta",
                        "document": (
                            "A disciplined founder reduced burn before fundraising."
                        ),
                        "metadata": {
                            "tool_name": "quant_case",
                            "retrieval_source": "raw-retrieval",
                            "item_kind": "raw-kind",
                            "rag_row_id": "raw-row-id",
                            "occurrence_index": 999,
                            "custom_flag": "keep-me-too",
                        },
                        "similarity": 0.89,
                    }
                ]
            }
        ),
    )
    response = await service.retrieve(
        RetrievalRequest(
            query=RetrievalQuery(text="capital discipline"),
            enabled_sources=EnabledRetrievalSources(
                memory=False,
                knowledge=True,
                success_cases=True,
                domain_knowledge=False,
            ),
        )
    )

    knowledge_item = next(
        item
        for source_result in response.source_results
        if source_result.source == "knowledge"
        for item in source_result.items
    )
    success_case_item = next(
        item
        for source_result in response.source_results
        if source_result.source == "success_cases"
        for item in source_result.items
    )

    assert knowledge_item.metadata["retrieval_source"] == "knowledge"
    assert knowledge_item.metadata["item_kind"] == "knowledge_entry"
    assert knowledge_item.metadata["category"] == "cfo"
    assert knowledge_item.metadata["knowledge_source"] == "finance_reference"
    assert knowledge_item.metadata["upstream_metadata"] == {
        "category": "raw-category",
        "knowledge_source": "raw-source",
        "retrieval_source": "raw-retrieval",
        "item_kind": "raw-kind",
        "custom_flag": "keep-me",
    }
    assert knowledge_item.provenance.metadata["category"] == "cfo"
    assert knowledge_item.provenance.metadata["knowledge_source"] == "finance_reference"

    assert success_case_item.metadata["retrieval_source"] == "success_cases"
    assert success_case_item.metadata["item_kind"] == "success_cases"
    assert success_case_item.metadata["rag_row_id"] == "case_meta"
    assert success_case_item.metadata["occurrence_index"] == 1
    assert success_case_item.metadata["upstream_metadata"] == {
        "tool_name": "quant_case",
        "retrieval_source": "raw-retrieval",
        "item_kind": "raw-kind",
        "rag_row_id": "raw-row-id",
        "occurrence_index": 999,
        "custom_flag": "keep-me-too",
    }
    assert success_case_item.provenance.metadata["rag_row_id"] == "case_meta"
    assert success_case_item.provenance.metadata["occurrence_index"] == 1


@pytest.mark.asyncio
async def test_default_selection_interleaves_by_source_instead_of_fanout_order() -> (
    None
):
    document = AnswerDocument.create(
        document_id="doc-interleaved-memory",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="Memory retrieval result.",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="graph-interleaved-memory",
        run_id="run-interleaved-memory",
        session_id="thread_override",
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    memory_context = MemoryContext(
        session_interactions=[
            Interaction(
                interaction_id="memory_1",
                session_id="thread_override",
                query="Memory 1",
                response_summary="memory 1",
                document=document,
                attribution=attribution,
                similarity=0.61,
            ),
            Interaction(
                interaction_id="memory_2",
                session_id="thread_override",
                query="Memory 2",
                response_summary="memory 2",
                document=document,
                attribution=attribution,
                similarity=0.60,
            ),
            Interaction(
                interaction_id="memory_3",
                session_id="thread_override",
                query="Memory 3",
                response_summary="memory 3",
                document=document,
                attribution=attribution,
                similarity=0.59,
            ),
        ]
    )
    service = ContextRetrievalService(
        memory_service=FakeMemoryService(memory_context),
        knowledge_store=FakeKnowledgeStore(
            [
                KnowledgeEntry(
                    id="knowledge_top",
                    category="cfo",
                    source="finance_reference",
                    title="Knowledge top",
                    content="knowledge",
                    similarity=0.93,
                )
            ]
        ),
        rag_store=FakeRagStore(
            {
                "success_cases": [
                    {
                        "id": "success_top",
                        "document": "success",
                        "metadata": {"tool_name": "quant_success"},
                        "similarity": 0.87,
                    }
                ],
                "domain_knowledge": [
                    {
                        "id": "domain_top",
                        "document": "domain",
                        "metadata": {"topic": "cash"},
                        "similarity": 0.79,
                    }
                ],
            }
        ),
    )
    response = await service.retrieve(
        RetrievalRequest(
            query=RetrievalQuery(
                text="selection fairness", session_id="thread_override"
            ),
            enabled_sources=EnabledRetrievalSources(domain_knowledge=True),
            max_selected_items=3,
        )
    )

    assert [item.source for item in response.selected_context.items] == [
        "knowledge",
        "success_cases",
        "domain_knowledge",
    ]


@pytest.mark.asyncio
async def test_retrieval_fanout_runs_independent_sources_in_parallel() -> None:
    barrier = FanoutBarrier(expected=4)
    service = ContextRetrievalService(
        memory_service=BarrierMemoryService(barrier),
        knowledge_store=BarrierKnowledgeStore(barrier),
        rag_store=BarrierRagStore(barrier),
    )

    response = await service.retrieve(
        RetrievalRequest(
            query=RetrievalQuery(text="parallel fanout", session_id="thread_parallel"),
            enabled_sources=EnabledRetrievalSources(domain_knowledge=True),
        )
    )

    assert set(barrier.started) == {
        "memory",
        "knowledge",
        "success_cases",
        "domain_knowledge",
    }
    assert tuple(source_result.source for source_result in response.source_results) == (
        "memory",
        "knowledge",
        "success_cases",
        "domain_knowledge",
    )


@pytest.mark.asyncio
async def test_retrieval_fanout_degrades_when_one_optional_source_fails() -> None:
    class FailingKnowledgeStore:
        async def search(
            self,
            *_args: object,
            **_kwargs: object,
        ) -> list[KnowledgeEntry]:
            raise TimeoutError("embedding provider timed out")

    rag_store = FakeRagStore(_build_rag_results())
    service = ContextRetrievalService(
        knowledge_store=FailingKnowledgeStore(),
        rag_store=rag_store,
    )

    response = await service.retrieve(
        RetrievalRequest(
            query=RetrievalQuery(text="degraded retrieval"),
            enabled_sources=EnabledRetrievalSources(
                memory=False,
                knowledge=True,
                success_cases=True,
                domain_knowledge=False,
            ),
        )
    )

    assert tuple(source.source for source in response.source_results) == (
        "success_cases",
    )
    assert response.selected_context.items


def test_provenance_map_from_entries_rejects_duplicate_provenance_ids() -> None:
    entry = ProvenanceMappingEntry(
        provenance_id="dup_prov",
        source="knowledge",
        item_id="item_1",
        item_kind="knowledge_entry",
        source_kind="document",
        title="First",
    )

    with pytest.raises(ValueError, match="Duplicate provenance_id"):
        ProvenanceMap.from_entries(
            [
                entry,
                ProvenanceMappingEntry(
                    provenance_id="dup_prov",
                    source="success_cases",
                    item_id="item_2",
                    item_kind="success_cases",
                    source_kind="derived",
                    title="Second",
                ),
            ]
        )


@pytest.mark.asyncio
async def test_blank_knowledge_tags_are_dropped_before_search_filters() -> None:
    knowledge_store = FakeKnowledgeStore(_build_knowledge_entries())
    service = ContextRetrievalService(knowledge_store=knowledge_store)
    request = RetrievalRequest(
        query=RetrievalQuery(text="tag cleanup"),
        enabled_sources=EnabledRetrievalSources(
            memory=False,
            knowledge=True,
            success_cases=False,
            domain_knowledge=False,
        ),
        knowledge={"tags": ["runway", "   ", "", "\tplanning\t", "\n"]},
    )

    assert request.knowledge.tags == ("runway", "planning")

    await service.retrieve(request)

    assert knowledge_store.calls == [
        {
            "query": "tag cleanup",
            "category": None,
            "source": None,
            "tags": ["runway", "planning"],
            "k": 4,
        }
    ]


def test_retrieved_item_preserves_content_whitespace_and_opaque_text() -> None:
    item = knowledge_entry_to_retrieved_item(
        KnowledgeEntry(
            id="knowledge_whitespace",
            category="cfo",
            source="finance_reference",
            title="  Runway   memo\t",
            content="Alpha\t\tBeta [opaque:note]\n  Keep\tindent",
            similarity=0.91,
        )
    )

    assert item.title == "Runway memo"
    assert item.content == "Alpha\t\tBeta [opaque:note]\n  Keep\tindent"
    assert item.snippet == "Alpha Beta [opaque:note]\n Keep indent"


def test_success_case_title_fallback_uses_realistic_metadata_patterns() -> None:
    item = rag_document_to_retrieved_item(
        {
            "id": "case_realistic",
            "document": (
                "Query: How do I extend runway?\n"
                "Tools: quant_deep_scan, market_quote_history\n"
                "Output Schema: analysis"
            ),
            "metadata": {
                "tools_used": ["quant_deep_scan", "market_quote_history"],
                "query_preview": "How do I extend runway?",
                "output_schema": "analysis",
            },
            "similarity": 0.91,
        },
        source="success_cases",
    )

    assert item.title == (
        "quant_deep_scan, market_quote_history for How do I extend runway?"
    )


def test_content_preservation_survives_selected_context_item_construction() -> None:
    item = knowledge_entry_to_retrieved_item(
        KnowledgeEntry(
            id="knowledge_edge_whitespace",
            category="cfo",
            source="finance_reference",
            title="Edge spacing",
            content="  lead line\n\tbody stays indented\t\ntrail space  ",
            similarity=0.88,
        )
    )

    selected_item = to_selected_context_item(item)

    assert item.content == "  lead line\n\tbody stays indented\t\ntrail space  "
    assert (
        selected_item.content == "  lead line\n\tbody stays indented\t\ntrail space  "
    )
