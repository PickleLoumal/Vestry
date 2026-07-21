from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import AttributionIssue, EvidenceDraft
from vestry.runtime import (
    AnswerDocumentEvent,
    ArtifactEvent,
    ArtifactPayload,
    PhaseEvent,
    ProvenanceRecord,
    RetrievalEvent,
    RetrievalItem,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    ToolCallEvent,
    ToolResultEvent,
    VerificationEvent,
)


def _provenance_record(**overrides: object) -> ProvenanceRecord:
    payload: dict[str, object] = {
        "provenance_id": "prov_ledger_runway",
        "source_kind": "ledger",
        "title": "Runway snapshot",
        "snippet": "Monthly burn and cash balance from ledger aggregates.",
        "locator": {
            "uri": "ledger://analytics/runway",
            "path": "metrics.runway.months",
            "record_key": "runway_months",
        },
    }
    payload.update(overrides)
    return ProvenanceRecord.model_validate(payload)


def _artifact_payload(**overrides: object) -> ArtifactPayload:
    payload: dict[str, object] = {
        "artifact_id": "artifact_runway_table",
        "kind": "table",
        "title": "Runway detail",
        "mime_type": "application/json",
        "data": {
            "columns": ["metric", "value"],
            "rows": [["runway_months", 8.4]],
        },
        "source_ids": [],
    }
    payload.update(overrides)
    return ArtifactPayload.model_validate(payload)


def _compile_answer(*, run_id: str, markdown: str):
    attribution_run = AttributionRun.open(
        run_id=run_id,
        session_id="session_langgraph_runtime_scaffold",
    )
    snapshot = attribution_run.freeze()
    return snapshot, AnswerAttributor.compile(
        raw_markdown=markdown,
        evidence=snapshot,
    )


def test_validation_issue_merge_preserves_sentence_citation_graph() -> None:
    from vestry.orchestrator.langgraph.nodes import _answer_with_validation_issues

    attribution_run = AttributionRun.open(
        run_id="run_validation_issue_citations",
        session_id="session_langgraph_runtime_scaffold",
    )
    handle = attribution_run.ingest_tool_result(
        call_id="call_validation_issue_citations",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Liquidity status",
                display_value="stable",
                source_revision="ledger-v1",
                locator="liquidity.status",
            ),
        ),
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Liquidity is stable.[cite:{handle.alias}]",
        evidence=attribution_run.freeze(),
    )
    issues = (
        AttributionIssue(
            code="SEMANTIC_CHECK_PENDING",
            severity="warning",
            message="Semantic support remains pending.",
        ),
    )

    updated = _answer_with_validation_issues(answer, issues)

    terminal_group_ids = {
        inline.citation_group_id
        for block in updated.document.blocks
        if block.type == "paragraph"
        for inline in block.inlines
        if inline.type == "terminal_citation"
    }
    assert terminal_group_ids == {
        group.citation_group_id for group in updated.attribution.citation_groups
    }
    assert updated.attribution.sentence_spans == answer.attribution.sentence_spans
    assert updated.attribution.issues == issues


def test_verification_taxonomy_keeps_integrity_errors_fatal() -> None:
    from vestry.orchestrator.langgraph.nodes import _is_fatal_attribution_issue

    assert _is_fatal_attribution_issue(
        AttributionIssue(
            code="SOURCE_VALUE_HASH_MISMATCH",
            severity="error",
            message="Canonical source value changed.",
        )
    )
    assert not _is_fatal_attribution_issue(
        AttributionIssue(
            code="QUANTITY_UNIT_MISMATCH",
            severity="error",
            message="Display unit needs claim-local review.",
            evidence_id="evidence-1",
        )
    )
    assert not _is_fatal_attribution_issue(
        AttributionIssue(
            code="FORMULA_QUANTITY_IDENTITY_MISMATCH",
            severity="error",
            message="One derived claim has incompatible quantity identities.",
            evidence_id="evidence-formula",
        )
    )


def test_dream_profile_quantities_become_current_run_evidence() -> None:
    from vestry.orchestrator.langgraph.nodes import (
        _retrieved_profile_quantity_evidence,
    )
    from vestry.orchestrator.langgraph.retrieval.types import (
        RetrievalState,
        SelectedContext,
        SelectedContextItem,
    )

    retrieval = RetrievalState(
        selected_context=SelectedContext(
            query="project monthly spending",
            sources=("memory",),
            items=(
                SelectedContextItem(
                    item_id="dream-profile",
                    source="memory",
                    item_kind="dream_financial_profile",
                    title="Dream financial profile",
                    content="月度预算为 16,000 HKD, 目标储蓄率为 30%。",
                    provenance_id="prov-dream-profile",
                ),
            ),
        ),
        retrieved_item_count=1,
        selected_item_count=1,
    )
    context = SimpleNamespace(
        context={"retrieval": retrieval.model_dump(mode="json")}
    )

    profile_evidence = _retrieved_profile_quantity_evidence(context)

    assert len(profile_evidence) == 1
    provenance_id, drafts = profile_evidence[0]
    assert provenance_id == "prov-dream-profile"
    assert [draft.quantity.dimension for draft in drafts] == [
        "currency",
        "percentage",
    ]
    assert drafts[0].quantity.decimal_value == Decimal("16000")
    assert drafts[0].metadata["source_title"] == "Dream financial profile"


class _DummyClient:
    def __init__(self, label: str, *, enabled: bool = True) -> None:
        self.label = label
        self.enabled = enabled
        self.closed = False
        self.warmed = False

    async def prewarm_transport(self) -> None:
        self.warmed = True

    async def close(self) -> None:
        self.closed = True

    async def create(self, **_: Any) -> dict[str, Any]:
        return {"label": self.label}


@pytest.mark.asyncio
async def test_provider_registry_prewarms_enabled_transports_in_background() -> None:
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import ProviderName

    xai = _DummyClient("xai")
    gemini = _DummyClient("gemini", enabled=False)
    glm = _DummyClient("glm")
    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=ProviderName.GLM,
            xai_model="grok-test",
            gemini_model="gemini-test",
            glm_model="glm-test",
        ),
        xai_factory=lambda: xai,
        gemini_factory=lambda: gemini,
        glm_factory=lambda: glm,
    )

    statuses = await registry.prewarm_transports()

    assert statuses == {"xai": "warmed", "gemini": "disabled", "glm": "warmed"}
    assert xai.warmed is True
    assert gemini.warmed is False
    assert glm.warmed is True


def test_provider_registry_resolves_xai_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.providers import xai as xai_provider_module
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import ProviderName

    monkeypatch.setattr(
        xai_provider_module,
        "XAIResponsesClient",
        lambda: _DummyClient("xai"),
    )

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=ProviderName.GEMINI,
            xai_model="grok-test",
            gemini_model="gemini-test",
        )
    )

    resolved = registry.resolve(provider=ProviderName.XAI)

    assert resolved.name is ProviderName.XAI
    assert resolved.model == "grok-test"
    assert resolved.client.label == "xai"
    assert resolved.capabilities.supports_request_metadata is False
    assert resolved.capabilities.supports_non_streaming is True


def test_provider_registry_resolves_gemini_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.providers import gemini as gemini_provider_module
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import ProviderName

    monkeypatch.setattr(
        gemini_provider_module,
        "GeminiResponsesClient",
        lambda: _DummyClient("gemini"),
    )

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=ProviderName.XAI,
            xai_model="grok-test",
            gemini_model="gemini-test",
        )
    )

    resolved = registry.resolve(provider=ProviderName.GEMINI)

    assert resolved.name is ProviderName.GEMINI
    assert resolved.model == "gemini-test"
    assert resolved.client.label == "gemini"
    assert resolved.capabilities.supports_request_metadata is False
    assert resolved.capabilities.supports_non_streaming is False


def test_provider_registry_resolves_glm_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.providers import glm as glm_provider_module
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import ProviderName

    monkeypatch.setattr(
        glm_provider_module,
        "GLMResponsesClient",
        lambda: _DummyClient("glm"),
    )

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=ProviderName.XAI,
            xai_model="grok-test",
            gemini_model="gemini-test",
            glm_model="glm-test",
        )
    )

    resolved = registry.resolve(provider=ProviderName.GLM)

    assert resolved.name is ProviderName.GLM
    assert resolved.model == "glm-test"
    assert resolved.client.label == "glm"
    assert resolved.capabilities.supports_request_metadata is False
    assert resolved.capabilities.supports_non_streaming is True


def test_provider_registry_rejects_unknown_provider_name() -> None:
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import ProviderName

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=ProviderName.XAI,
            xai_model="grok-test",
            gemini_model="gemini-test",
        ),
        xai_factory=lambda: _DummyClient("xai"),
        gemini_factory=lambda: _DummyClient("gemini"),
    )

    with pytest.raises(ValueError, match="Unsupported provider"):
        registry.resolve(provider="deepseek")


def test_provider_registry_rejects_disabled_provider_client() -> None:
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import ProviderName

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=ProviderName.XAI,
            xai_model="grok-test",
            gemini_model="gemini-test",
        ),
        xai_factory=lambda: _DummyClient("xai", enabled=False),
        gemini_factory=lambda: _DummyClient("gemini"),
    )

    with pytest.raises(RuntimeError, match="Provider 'xai' is disabled"):
        registry.resolve(provider=ProviderName.XAI)


def test_provider_registry_normalizes_blank_provider_model_override_to_default() -> (
    None
):
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import ProviderName

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=ProviderName.XAI,
            xai_model="grok-test",
            gemini_model="gemini-test",
        ),
        xai_factory=lambda: _DummyClient("xai"),
        gemini_factory=lambda: _DummyClient("gemini"),
    )

    resolved = registry.resolve(provider=ProviderName.XAI, provider_model="   ")

    assert resolved.model == "grok-test"


def test_provider_defaults_reject_blank_default_models() -> None:
    from vestry.orchestrator.langgraph.providers.base import ProviderDefaults
    from vestry.orchestrator.langgraph.types import ProviderName

    with pytest.raises(ValueError, match="xai_model"):
        ProviderDefaults(
            default_provider=ProviderName.XAI,
            xai_model="   ",
            gemini_model="gemini-test",
        )

    with pytest.raises(ValueError, match="gemini_model"):
        ProviderDefaults(
            default_provider=ProviderName.GEMINI,
            xai_model="grok-test",
            gemini_model="\n\t",
        )


def test_provider_registry_requires_explicit_default_when_provider_omitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph.providers import base as provider_base_module
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )

    monkeypatch.setattr(provider_base_module.settings, "llm_provider", "gemini")

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            xai_model="grok-test",
            gemini_model="gemini-test",
        ),
        xai_factory=lambda: _DummyClient("xai"),
        gemini_factory=lambda: _DummyClient("gemini"),
    )

    with pytest.raises(ValueError, match="No default provider configured"):
        registry.resolve(provider=None)


def test_provider_registry_uses_explicit_default_provider() -> None:
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import ProviderName

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider=ProviderName.GEMINI,
            xai_model="grok-test",
            gemini_model="gemini-test",
        ),
        xai_factory=lambda: _DummyClient("xai"),
        gemini_factory=lambda: _DummyClient("gemini"),
    )

    resolved = registry.resolve(provider=None)

    assert resolved.name is ProviderName.GEMINI
    assert resolved.client.label == "gemini"


def test_provider_registry_rejects_unsupported_explicit_default_on_resolution() -> None:
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )

    registry = ProviderRegistry(
        defaults=ProviderDefaults(
            default_provider="deepseek",
            xai_model="grok-test",
            gemini_model="gemini-test",
        ),
        xai_factory=lambda: _DummyClient("xai"),
        gemini_factory=lambda: _DummyClient("gemini"),
    )

    with pytest.raises(ValueError, match="Unsupported provider 'deepseek'"):
        registry.resolve(provider=None)


def test_graph_run_request_validates_provider_and_metadata_early() -> None:
    from vestry.orchestrator.langgraph.types import GraphRunRequest, ProviderName

    request = GraphRunRequest(
        run_id="run_request_valid",
        query="Check runway",
        provider="xai",
        metadata={"filters": {"accounts": ["cash"]}},
    )

    assert request.provider is ProviderName.XAI
    assert isinstance(request.metadata, Mapping)
    assert isinstance(request.metadata["filters"], Mapping)

    with pytest.raises(ValueError, match="Unsupported provider"):
        GraphRunRequest(
            run_id="run_bad_provider",
            query="Check runway",
            provider="deepseek",
        )

    with pytest.raises(TypeError, match="valid JSON value"):
        GraphRunRequest(
            run_id="run_bad_metadata",
            query="Check runway",
            provider=ProviderName.XAI,
            metadata={"invalid": object()},
        )


def test_graph_run_request_normalizes_identity_fields() -> None:
    from vestry.orchestrator.langgraph.types import GraphRunRequest, ProviderName

    request = GraphRunRequest(
        run_id="  run_identity  ",
        query="Check runway",
        provider=ProviderName.XAI,
        graph_name="  vestry_langgraph_custom  ",
        thread_id="  thread_123  ",
        assistant_id="  assistant_456  ",
        provider_model="  grok-4-test  ",
    )

    assert request.run_id == "run_identity"
    assert request.graph_name == "vestry_langgraph_custom"
    assert request.thread_id == "thread_123"
    assert request.assistant_id == "assistant_456"
    assert request.provider_model == "grok-4-test"

    blank_optional_ids = GraphRunRequest(
        run_id="run_identity_blank_optional",
        query="Check runway",
        provider=ProviderName.XAI,
        thread_id="   ",
        assistant_id="\n\t",
        provider_model="   ",
    )

    assert blank_optional_ids.thread_id is None
    assert blank_optional_ids.assistant_id is None
    assert blank_optional_ids.provider_model is None


def test_graph_node_context_and_state_updates_are_deeply_immutable() -> None:
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphNodeResult,
        GraphPhase,
        GraphRunRequest,
        GraphRunResult,
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )

    provider_capabilities = ProviderCapabilities(
        supports_request_metadata=False,
        supports_reasoning_encryption=True,
        supports_non_streaming=True,
        supports_tool_resumption=True,
    )
    provider = ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=_DummyClient("xai"),
        capabilities=provider_capabilities,
    )
    assert provider.capabilities is provider_capabilities

    request = GraphRunRequest(
        run_id="run_immutability",
        query="Check runway",
        provider=ProviderName.XAI,
    )
    node_context = GraphNodeContext(
        request=request,
        provider=provider,
        phase=GraphPhase.PLANNING,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.BOOTSTRAP,
        phase_history=(GraphPhase.BOOTSTRAP,),
        events=(),
        context={"plan": {"steps": ["retrieve", "synthesize"]}},
        provenance=(),
        artifacts=(),
        draft_markdown=None,
        draft_visibility="user",
        attribution_snapshot=None,
        attributed_answer=None,
        usage=None,
        output=None,
        error=None,
    )
    node_result = GraphNodeResult(
        state_updates={"result": {"sources": ["ledger"]}},
    )
    mutable_nested = {"rows": ["2026-03"]}
    graph_result = GraphRunResult(
        request=request,
        provider=provider,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.PLANNING,
        phase_history=(GraphPhase.BOOTSTRAP, GraphPhase.PLANNING),
        events=(),
        context=MappingProxyType({"artifact": mutable_nested}),
        output=None,
        error=None,
    )

    assert isinstance(node_context.context, Mapping)
    assert isinstance(node_context.context["plan"], Mapping)
    assert isinstance(node_context.context["plan"]["steps"], tuple)
    assert isinstance(node_result.state_updates, Mapping)
    assert isinstance(node_result.state_updates["result"], Mapping)
    assert isinstance(node_result.state_updates["result"]["sources"], tuple)
    assert isinstance(graph_result.context["artifact"], Mapping)
    assert isinstance(graph_result.context["artifact"]["rows"], tuple)

    with pytest.raises(TypeError):
        node_context.context["plan"] = {}
    with pytest.raises(TypeError):
        node_context.context["plan"]["next"] = "verify"
    with pytest.raises(AttributeError):
        node_context.context["plan"]["steps"].append("verify")
    with pytest.raises(TypeError):
        node_result.state_updates["result"] = {}
    with pytest.raises(TypeError):
        node_result.state_updates["result"]["status"] = "done"
    with pytest.raises(AttributeError):
        node_result.state_updates["result"]["sources"].append("memory")
    with pytest.raises(TypeError):
        graph_result.context["artifact"]["extra"] = "blocked"
    with pytest.raises(AttributeError):
        graph_result.context["artifact"]["rows"].append("2026-04")


def test_public_value_objects_coerce_list_inputs_to_tuples() -> None:
    from vestry.orchestrator.langgraph.types import (
        GraphNodeContext,
        GraphPhase,
        GraphRunRequest,
        GraphRunResult,
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
        RetrievalRecord,
        ToolResultRecord,
        VerificationRecord,
    )

    provenance = _provenance_record()
    artifact = _artifact_payload()
    verification_issue = AttributionIssue(
        code="ROUNDED_OUTPUT",
        severity="warning",
        message="Rounded output",
    )
    start_event = RunStartedEvent(
        run_id="run_value_object",
        sequence=0,
        graph="vestry_langgraph",
        input="Check runway",
    )
    provider = ResolvedProvider(
        name=ProviderName.XAI,
        model="grok-test",
        client=_DummyClient("xai"),
        capabilities=ProviderCapabilities(
            supports_request_metadata=False,
            supports_reasoning_encryption=True,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )
    request = GraphRunRequest(
        run_id="run_value_object",
        query="Check runway",
        provider=ProviderName.XAI,
    )

    retrieval = RetrievalRecord(
        source="ledger",
        query="runway",
        items=[RetrievalItem(provenance=provenance, score=0.9)],
    )
    tool_result = ToolResultRecord(
        call_id="call_1",
        tool_name="quant_deep_scan",
        status="success",
        artifacts=[artifact],
    )
    verification = VerificationRecord(
        status="passed",
        summary="Verified",
        graph_hash="0" * 64,
        issues=[verification_issue],
    )
    context = GraphNodeContext(
        request=request,
        provider=provider,
        phase=GraphPhase.PLANNING,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.PLANNING,
        phase_history=[GraphPhase.BOOTSTRAP, GraphPhase.PLANNING],
        events=[start_event],
        context={"plan": {"steps": ["retrieve"]}},
        provenance=[provenance],
        artifacts=[artifact],
        draft_markdown="Runway stable.",
        draft_visibility="user",
        attribution_snapshot=None,
        attributed_answer=None,
        usage=None,
        output=None,
        error=None,
    )
    result = GraphRunResult(
        request=request,
        provider=provider,
        status=GraphRunStatus.RUNNING,
        current_phase=GraphPhase.PLANNING,
        phase_history=[GraphPhase.BOOTSTRAP, GraphPhase.PLANNING],
        events=[start_event],
        context={"summary": {"lines": ["Runway stable."]}},
        output=None,
        error=None,
    )

    assert isinstance(retrieval.items, tuple)
    assert isinstance(tool_result.artifacts, tuple)
    assert isinstance(verification.issues, tuple)
    assert isinstance(context.phase_history, tuple)
    assert isinstance(context.events, tuple)
    assert isinstance(context.provenance, tuple)
    assert isinstance(context.artifacts, tuple)
    assert isinstance(result.phase_history, tuple)
    assert isinstance(result.events, tuple)

    with pytest.raises(AttributeError):
        retrieval.items.append(RetrievalItem(provenance=provenance, score=0.8))
    with pytest.raises(AttributeError):
        verification.issues.append(verification_issue)
    with pytest.raises(AttributeError):
        context.phase_history.append(GraphPhase.RETRIEVAL)
    with pytest.raises(AttributeError):
        context.events.append(start_event)
    with pytest.raises(AttributeError):
        result.events.append(start_event)


def test_tool_result_record_validates_and_freezes_output() -> None:
    from vestry.orchestrator.langgraph.types import ToolResultRecord

    tool_result = ToolResultRecord(
        call_id="call_output",
        tool_name="quant_deep_scan",
        status="success",
        output={"summary": {"months": [8.4]}},
    )

    assert isinstance(tool_result.output, Mapping)
    assert isinstance(tool_result.output["summary"], Mapping)
    assert isinstance(tool_result.output["summary"]["months"], tuple)

    with pytest.raises(TypeError):
        tool_result.output["summary"] = {}
    with pytest.raises(AttributeError):
        tool_result.output["summary"]["months"].append(9.1)

    with pytest.raises(TypeError, match="valid JSON value"):
        ToolResultRecord(
            call_id="call_bad_output",
            tool_name="quant_deep_scan",
            status="error",
            output={"invalid": object()},
        )


def test_langgraph_app_compiles_with_injected_stub_nodes() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices, LangGraphApp
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName

    async def _empty_node(_context):
        return GraphNodeResult()

    app = LangGraphApp(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_empty_node,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    compiled = app.compile()

    assert hasattr(compiled, "ainvoke")
    assert compiled is app.compile()


@pytest.mark.asyncio
async def test_graph_runtime_traverses_phases_and_builds_typed_output() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import (
        GraphNodeResult,
        GraphPhase,
        ProviderName,
        RetrievalRecord,
        ToolCallRecord,
        ToolResultRecord,
        VerificationRecord,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    provenance = _provenance_record()
    artifact = _artifact_payload()
    phase_artifact = _artifact_payload(artifact_id="artifact_runway_summary")
    attribution_snapshot, attributed_answer = _compile_answer(
        run_id="run_langgraph_1",
        markdown="Runway looks stable.",
    )
    seen_current_phases: list[GraphPhase] = []

    async def _planning(context):
        seen_current_phases.append(context.current_phase)
        assert context.request.query == "How healthy is my runway?"
        return GraphNodeResult(
            message="Execution plan prepared.",
            state_updates={"plan_id": "plan_runway", "intent": "runway_check"},
        )

    async def _retrieval(context):
        seen_current_phases.append(context.current_phase)
        assert context.context["plan_id"] == "plan_runway"
        return GraphNodeResult(
            retrievals=(
                RetrievalRecord(
                    source="ledger",
                    query="runway context",
                    items=(RetrievalItem(provenance=provenance, score=0.99),),
                    duration_ms=6,
                ),
            ),
            state_updates={"retrieval_count": 1},
        )

    async def _tool_execution(context):
        assert context.context["retrieval_count"] == 1
        return GraphNodeResult(
            tool_calls=(
                ToolCallRecord(
                    call_id="call_runway_scan",
                    tool_name="quant_deep_scan",
                    arguments={"window_months": 3},
                ),
            ),
            tool_results=(
                ToolResultRecord(
                    call_id="call_runway_scan",
                    tool_name="quant_deep_scan",
                    status="success",
                    summary="Computed runway from ledger aggregates.",
                    output={"runway_months": 8.4},
                    artifacts=(artifact,),
                    duration_ms=12,
                ),
            ),
            state_updates={"tool_success": True},
        )

    async def _synthesis(context):
        assert context.context["tool_success"] is True
        return GraphNodeResult(
            provenance=(provenance,),
            artifacts=(phase_artifact,),
            draft_markdown="Runway looks stable.",
            attribution_snapshot=attribution_snapshot,
        )

    async def _verification(context):
        assert context.draft_markdown == "Runway looks stable."
        assert context.attribution_snapshot == attribution_snapshot
        assert context.attributed_answer is None
        return GraphNodeResult(
            attributed_answer=attributed_answer,
            verification=VerificationRecord(
                status="passed",
                summary="Validated the attributed answer contract.",
                graph_hash=attributed_answer.attribution.graph_hash,
                checked_claim_count=len(attributed_answer.attribution.claims),
            ),
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_planning,
            retrieval=_retrieval,
            tool_execution=_tool_execution,
            synthesis=_synthesis,
            verification=_verification,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_langgraph_1",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
            metadata={"surface": "test"},
        )
    )

    assert result.provider.name is ProviderName.XAI
    assert result.status.value == "completed"
    assert result.phase_history == (
        GraphPhase.BOOTSTRAP,
        GraphPhase.PLANNING,
        GraphPhase.RETRIEVAL,
        GraphPhase.TOOL_EXECUTION,
        GraphPhase.SYNTHESIS,
        GraphPhase.VERIFICATION,
    )
    assert result.context == {
        "plan_id": "plan_runway",
        "intent": "runway_check",
        "retrieval_count": 1,
        "tool_success": True,
    }
    assert result.output is not None
    assert result.output.document.plain_text == "Runway looks stable."
    assert result.output.attribution == attributed_answer.attribution
    assert result.output.artifacts[0].artifact_id == "artifact_runway_table"
    assert result.output.artifacts[1].artifact_id == "artifact_runway_summary"
    assert seen_current_phases == [GraphPhase.PLANNING, GraphPhase.RETRIEVAL]

    assert isinstance(result.events[0], RunStartedEvent)
    assert isinstance(result.events[-1], RunCompletedEvent)
    assert any(isinstance(event, RetrievalEvent) for event in result.events)
    assert any(isinstance(event, ToolCallEvent) for event in result.events)
    assert any(isinstance(event, ToolResultEvent) for event in result.events)
    assert any(isinstance(event, VerificationEvent) for event in result.events)
    assert any(isinstance(event, AnswerDocumentEvent) for event in result.events)

    last_tool_result_index = max(
        index
        for index, event in enumerate(result.events)
        if isinstance(event, ToolResultEvent)
    )
    last_artifact_index = max(
        index
        for index, event in enumerate(result.events)
        if isinstance(event, ArtifactEvent)
    )
    verification_index = next(
        index
        for index, event in enumerate(result.events)
        if isinstance(event, VerificationEvent)
    )
    completed_index = next(
        index
        for index, event in enumerate(result.events)
        if isinstance(event, RunCompletedEvent)
    )
    assert last_tool_result_index < verification_index < completed_index
    assert last_artifact_index < verification_index
    verification_event = next(
        event for event in result.events if isinstance(event, VerificationEvent)
    )
    assert verification_event.graph_hash == attributed_answer.attribution.graph_hash
    assert verification_event.checked_claim_count == len(
        attributed_answer.attribution.claims
    )
    assert any(
        isinstance(event, ArtifactEvent)
        and event.artifact.artifact_id == "artifact_runway_summary"
        for event in result.events
    )

    phase_events = [event for event in result.events if isinstance(event, PhaseEvent)]
    assert [(event.phase, event.status) for event in phase_events] == [
        ("bootstrap", "started"),
        ("bootstrap", "completed"),
        ("planning", "started"),
        ("planning", "completed"),
        ("retrieval", "started"),
        ("retrieval", "completed"),
        ("tool_execution", "started"),
        ("tool_execution", "completed"),
        ("synthesis", "started"),
        ("synthesis", "completed"),
        ("verification", "started"),
        ("verification", "completed"),
    ]


@pytest.mark.asyncio
async def test_graph_delivers_flagged_answer_without_restarting_synthesis() -> None:
    from vestry.agents.guardian import GuardianAgent
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.nodes import VerificationNodeService
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import (
        GraphNodeResult,
        GraphPhase,
        ProviderName,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    snapshot, _ = _compile_answer(
        run_id="run_flagged_attribution",
        markdown="Lydia appears frequently.",
    )
    synthesis_calls = 0

    async def _synthesis(_context):
        nonlocal synthesis_calls
        synthesis_calls += 1
        return GraphNodeResult(
            draft_markdown="Lydia appears in 4 recent transactions.",
            attribution_snapshot=snapshot,
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=VerificationNodeService(guardian_agent=GuardianAgent()),
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_flagged_attribution",
            query="Who have I been seeing frequently?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status.value == "completed"
    assert synthesis_calls == 1
    assert result.phase_history.count(GraphPhase.SYNTHESIS) == 1
    assert result.phase_history.count(GraphPhase.VERIFICATION) == 1
    assert result.output is not None
    assert result.output.document.plain_text == (
        "Lydia appears in 4 recent transactions."
    )
    assert {issue.code for issue in result.output.attribution.issues} == {
        "BARE_QUANTITY"
    }
    assert result.output.attribution.issues[0].severity == "warning"
    assert result.output.attribution.assessments[0].status == "unsupported"
    verification_event = next(
        event for event in result.events if event.event == "verification"
    )
    assert verification_event.status == "flagged"


@pytest.mark.asyncio
async def test_graph_degrades_unknown_value_alias_to_a_flagged_claim() -> None:
    from vestry.agents.guardian import GuardianAgent
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.nodes import VerificationNodeService
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    snapshot, _ = _compile_answer(
        run_id="run_unknown_alias",
        markdown="Lydia appears frequently.",
    )

    async def _synthesis(_context):
        return GraphNodeResult(
            draft_markdown="Observed count: [value:e_00000000000000000000].",
            attribution_snapshot=snapshot,
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=VerificationNodeService(guardian_agent=GuardianAgent()),
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_unknown_alias",
            query="Who have I been seeing frequently?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status.value == "completed"
    assert result.output is not None
    assert result.output.document.plain_text == "Observed count: …."
    assert {issue.code for issue in result.output.attribution.issues} == {
        "UNKNOWN_EVIDENCE_ALIAS"
    }
    assert result.output.attribution.issues[0].severity == "warning"
    assert result.output.attribution.issues[0].claim_id is not None
    assert result.output.attribution.assessments[0].status == "unverifiable"
    assert result.output.attribution.assessments[0].confidence == 0


@pytest.mark.asyncio
async def test_graph_withholds_an_unclosed_value_marker_from_the_final_answer() -> None:
    from vestry.agents.guardian import GuardianAgent
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.nodes import VerificationNodeService
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    snapshot, _ = _compile_answer(
        run_id="run_unclosed_alias",
        markdown="Lydia appears frequently.",
    )

    async def _synthesis(_context):
        return GraphNodeResult(
            draft_markdown="Observed count: [value:e_00000000000000000000",
            attribution_snapshot=snapshot,
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=VerificationNodeService(guardian_agent=GuardianAgent()),
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_unclosed_alias",
            query="Who have I been seeing frequently?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status.value == "completed"
    assert result.output is not None
    assert result.output.document.plain_text == "Observed count: …"
    assert {issue.code for issue in result.output.attribution.issues} == {
        "MALFORMED_ATTRIBUTION_MARKER"
    }
    assert result.output.attribution.assessments[0].status == "unverifiable"
    assert result.output.attribution.assessments[0].confidence == 0


@pytest.mark.asyncio
async def test_graph_runtime_stream_yields_events_and_terminal_result() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    attribution_snapshot, attributed_answer = _compile_answer(
        run_id="run_stream_values_mode",
        markdown="Runway remains healthy.",
    )

    async def _synthesis(_context):
        return GraphNodeResult(
            draft_markdown="Runway remains healthy.",
            attribution_snapshot=attribution_snapshot,
            attributed_answer=attributed_answer,
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    updates = [
        update
        async for update in runtime.stream(
            GraphRunRequest(
                run_id="run_stream_values_mode",
                query="How healthy is my runway?",
                provider=ProviderName.XAI,
            )
        )
    ]

    events = [event for update in updates for event in update.events]
    result_updates = [update for update in updates if update.result is not None]

    assert result_updates
    assert len(result_updates) == 1
    assert result_updates[0].result is not None
    assert result_updates[0].result.status.value == "completed"
    assert result_updates[0].result.output is not None
    assert (
        result_updates[0].result.output.document.plain_text == "Runway remains healthy."
    )
    assert events[0].event == "run_started"
    assert any(event.event == "phase" for event in events)
    assert any(event.event == "answer_document" for event in events)
    assert events[-1].event == "run_completed"


@pytest.mark.asyncio
async def test_graph_runtime_service_emits_canonicalized_request_identifiers() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    attribution_snapshot, attributed_answer = _compile_answer(
        run_id="run_canonicalized",
        markdown="Runway is stable.",
    )

    async def _synthesis(_context):
        return GraphNodeResult(
            draft_markdown="Runway is stable.",
            attribution_snapshot=attribution_snapshot,
            attributed_answer=attributed_answer,
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="  run_canonicalized  ",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
            thread_id="  thread_canonical  ",
            assistant_id="  assistant_canonical  ",
            graph_name="  request_graph_identity  ",
            provider_model="  grok-canonical  ",
        )
    )

    assert result.request.run_id == "run_canonicalized"
    assert result.request.thread_id == "thread_canonical"
    assert result.request.assistant_id == "assistant_canonical"
    assert result.request.graph_name == "request_graph_identity"
    assert result.request.provider_model == "grok-canonical"
    assert result.provider.model == "grok-canonical"
    assert isinstance(result.events[0], RunStartedEvent)
    assert result.events[0].run_id == "run_canonicalized"
    assert result.events[0].thread_id == "thread_canonical"
    assert result.events[0].assistant_id == "assistant_canonical"


@pytest.mark.asyncio
async def test_graph_runtime_service_returns_failed_run_when_node_raises() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import (
        GraphNodeResult,
        GraphPhase,
        ProviderName,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _planning(_context):
        raise RuntimeError("planning node exploded")

    async def _empty_node(_context):
        return GraphNodeResult()

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_planning,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_empty_node,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_langgraph_failure",
            query="What failed?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status.value == "failed"
    assert result.current_phase is GraphPhase.PLANNING
    assert result.output is None
    assert isinstance(result.error, RunError)
    assert result.error.code == "PLANNING_FAILED"
    assert result.error.message == "planning node exploded"
    assert result.error.details == {
        "phase": "planning",
        "exception_type": "RuntimeError",
    }

    phase_events = [event for event in result.events if isinstance(event, PhaseEvent)]
    assert [(event.phase, event.status) for event in phase_events] == [
        ("bootstrap", "started"),
        ("bootstrap", "completed"),
        ("planning", "started"),
        ("planning", "failed"),
    ]
    assert isinstance(result.events[0], RunStartedEvent)
    assert isinstance(result.events[-1], RunFailedEvent)
    assert result.events[-1].error.code == "PLANNING_FAILED"


@pytest.mark.asyncio
async def test_graph_runtime_fails_when_provider_resolution_fails() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    class _ExplodingProviderRegistry:
        def resolve(self, **_kwargs):
            raise RuntimeError("provider registry exploded")

        async def close(self) -> None:
            return None

    async def _empty_node(_context):
        return GraphNodeResult()

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_empty_node,
            verification=_empty_node,
        ),
        provider_registry=_ExplodingProviderRegistry(),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_provider_failure",
            query="Which provider should run?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status.value == "failed"
    assert result.provider is None
    assert result.current_phase is None
    assert result.phase_history == ()
    assert result.output is None
    assert isinstance(result.error, RunError)
    assert result.error.code == "PROVIDER_RESOLUTION_FAILED"
    assert dict(result.error.details) == {
        "stage": "provider_resolution",
        "exception_type": "RuntimeError",
    }
    assert len(result.events) == 1
    assert isinstance(result.events[-1], RunFailedEvent)
    assert result.events[-1].error.code == "PROVIDER_RESOLUTION_FAILED"


@pytest.mark.asyncio
async def test_graph_runtime_service_returns_failed_run_when_bootstrap_fails() -> None:
    from vestry.orchestrator.langgraph import graph as graph_module
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import (
        GraphNodeResult,
        GraphPhase,
        ProviderName,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_empty_node,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    original_run_started_event = graph_module.RunStartedEvent

    class _ExplodingRunStartedEvent:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("bootstrap event exploded")

    graph_module.RunStartedEvent = _ExplodingRunStartedEvent
    try:
        result = await runtime.invoke(
            GraphRunRequest(
                run_id="run_bootstrap_failure",
                query="Why did bootstrap fail?",
                provider=ProviderName.XAI,
            )
        )
    finally:
        graph_module.RunStartedEvent = original_run_started_event

    assert result.status.value == "failed"
    assert result.current_phase is GraphPhase.BOOTSTRAP
    assert result.output is None
    assert isinstance(result.error, RunError)
    assert result.error.code == "BOOTSTRAP_FAILED"
    assert any(
        isinstance(event, PhaseEvent)
        and event.phase == "bootstrap"
        and event.status == "failed"
        for event in result.events
    )
    assert isinstance(result.events[-1], RunFailedEvent)
    assert result.events[-1].error.code == "BOOTSTRAP_FAILED"


@pytest.mark.asyncio
async def test_graph_runtime_service_returns_failed_run_when_finalize_fails() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_empty_node,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_finalize_failure",
            query="Why did finalize fail?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status.value == "failed"
    assert result.output is None
    assert isinstance(result.error, RunError)
    assert result.error.code == "FINALIZE_FAILED"
    assert isinstance(result.events[-1], RunFailedEvent)
    assert result.events[-1].error.code == "FINALIZE_FAILED"


@pytest.mark.asyncio
async def test_graph_runtime_service_uses_total_run_duration_not_last_phase_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.orchestrator.langgraph import graph as graph_module
    from vestry.orchestrator.langgraph import state as state_module
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    monkeypatch.setattr(
        state_module,
        "time",
        SimpleNamespace(perf_counter=lambda: 100.0),
    )
    monkeypatch.setattr(
        graph_module,
        "time",
        SimpleNamespace(perf_counter=lambda: 101.25),
    )

    async def _planning(_context):
        return GraphNodeResult(duration_ms=5)

    async def _retrieval(_context):
        return GraphNodeResult(duration_ms=7)

    async def _tool_execution(_context):
        return GraphNodeResult(duration_ms=11)

    attribution_snapshot, attributed_answer = _compile_answer(
        run_id="run_total_duration",
        markdown="Runway is stable.",
    )

    async def _synthesis(_context):
        return GraphNodeResult(
            duration_ms=13,
            draft_markdown="Runway is stable.",
            attribution_snapshot=attribution_snapshot,
            attributed_answer=attributed_answer,
        )

    async def _verification(_context):
        return GraphNodeResult(duration_ms=17)

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_planning,
            retrieval=_retrieval,
            tool_execution=_tool_execution,
            synthesis=_synthesis,
            verification=_verification,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_total_duration",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
        )
    )

    assert result.output is not None
    assert result.output.duration_ms == 1250
    assert result.output.duration_ms != 17


@pytest.mark.asyncio
async def test_graph_runtime_fails_when_result_state_is_malformed() -> None:
    from vestry.orchestrator.langgraph.state import build_initial_state
    from vestry.orchestrator.langgraph.types import (
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    class _MalformedCompiledGraph:
        async def ainvoke(self, _state):
            return ["not", "a", "mapping"]

    class _MalformedStateApp:
        def __init__(self) -> None:
            self.provider = ResolvedProvider(
                name=ProviderName.XAI,
                model="grok-test",
                client=_DummyClient("xai"),
                capabilities=ProviderCapabilities(
                    supports_request_metadata=False,
                    supports_reasoning_encryption=True,
                    supports_non_streaming=True,
                    supports_tool_resumption=True,
                ),
            )

        def build_initial_state(self, request):
            return build_initial_state(request, self.provider)

        def compile(self):
            return _MalformedCompiledGraph()

        def to_result(self, _state):
            raise TypeError("malformed state shape")

        async def close(self) -> None:
            return None

    runtime = GraphRuntimeService(app=_MalformedStateApp())

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_malformed_state",
            query="Why is the graph state malformed?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status is GraphRunStatus.FAILED
    assert result.provider is not None
    assert result.provider.name is ProviderName.XAI
    assert result.output is None
    assert isinstance(result.error, RunError)
    assert result.error.code == "GRAPH_RESULT_CONVERSION_FAILED"
    assert dict(result.error.details) == {
        "stage": "result_conversion",
        "exception_type": "TypeError",
    }
    assert isinstance(result.events[-1], RunFailedEvent)
    assert result.events[-1].error.code == "GRAPH_RESULT_CONVERSION_FAILED"


@pytest.mark.asyncio
async def test_result_fallback_handles_malformed_mapping_state() -> None:
    from vestry.orchestrator.langgraph.state import build_initial_state
    from vestry.orchestrator.langgraph.types import (
        GraphPhase,
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    class _MalformedMappingCompiledGraph:
        def __init__(self, provider: ResolvedProvider) -> None:
            self._provider = provider

        async def ainvoke(self, _state):
            return {
                "provider": self._provider,
                "current_phase": GraphPhase.PLANNING,
                "phase_history": [GraphPhase.BOOTSTRAP, GraphPhase.PLANNING],
                "events": ["bad-event"],
                "context": {"bad": object()},
            }

    class _MalformedMappingStateApp:
        def __init__(self) -> None:
            self.provider = ResolvedProvider(
                name=ProviderName.XAI,
                model="grok-test",
                client=_DummyClient("xai"),
                capabilities=ProviderCapabilities(
                    supports_request_metadata=False,
                    supports_reasoning_encryption=True,
                    supports_non_streaming=True,
                    supports_tool_resumption=True,
                ),
            )

        def build_initial_state(self, request):
            return build_initial_state(request, self.provider)

        def compile(self):
            return _MalformedMappingCompiledGraph(self.provider)

        def to_result(self, _state):
            raise TypeError("malformed mapping state")

        async def close(self) -> None:
            return None

    runtime = GraphRuntimeService(app=_MalformedMappingStateApp())

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_malformed_mapping_state",
            query="Why is the mapping-shaped graph state malformed?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status is GraphRunStatus.FAILED
    assert result.provider is not None
    assert result.provider.name is ProviderName.XAI
    assert result.current_phase is GraphPhase.PLANNING
    assert result.phase_history == (GraphPhase.BOOTSTRAP, GraphPhase.PLANNING)
    assert result.context == {}
    assert result.output is None
    assert isinstance(result.error, RunError)
    assert result.error.code == "GRAPH_RESULT_CONVERSION_FAILED"
    assert dict(result.error.details) == {
        "stage": "result_conversion",
        "exception_type": "TypeError",
        "preserved_event_count": 0,
        "dropped_event_count": 1,
        "first_invalid_event_index": 0,
        "first_invalid_event_type": "str",
        "first_invalid_event_error": "ValidationError",
        "context_sanitized": True,
        "context_preserved_key_count": 0,
        "context_dropped_path_count": 1,
        "context_dropped_paths": ("bad",),
    }
    assert len(result.events) == 1
    assert isinstance(result.events[-1], RunFailedEvent)
    assert result.events[-1].error.code == "GRAPH_RESULT_CONVERSION_FAILED"


@pytest.mark.asyncio
async def test_result_fallback_preserves_event_prefix_and_failure_details() -> None:
    from vestry.orchestrator.langgraph.state import build_initial_state
    from vestry.orchestrator.langgraph.types import (
        GraphPhase,
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    class _PrefixPreservingCompiledGraph:
        def __init__(self, provider: ResolvedProvider) -> None:
            self._provider = provider

        async def ainvoke(self, _state):
            return {
                "provider": self._provider,
                "current_phase": GraphPhase.PLANNING,
                "phase_history": [GraphPhase.BOOTSTRAP, GraphPhase.PLANNING],
                "events": [
                    RunStartedEvent(
                        run_id="run_prefix_preservation",
                        sequence=0,
                        graph="vestry_langgraph",
                        input="Check fallback prefix",
                    ),
                    PhaseEvent(
                        run_id="run_prefix_preservation",
                        sequence=1,
                        node="planning",
                        phase="planning",
                        status="started",
                    ),
                    "bad-event",
                ],
                "context": {"bad": object()},
            }

    class _PrefixPreservingStateApp:
        def __init__(self) -> None:
            self.provider = ResolvedProvider(
                name=ProviderName.XAI,
                model="grok-test",
                client=_DummyClient("xai"),
                capabilities=ProviderCapabilities(
                    supports_request_metadata=False,
                    supports_reasoning_encryption=True,
                    supports_non_streaming=True,
                    supports_tool_resumption=True,
                ),
            )

        def build_initial_state(self, request):
            return build_initial_state(request, self.provider)

        def compile(self):
            return _PrefixPreservingCompiledGraph(self.provider)

        def to_result(self, _state):
            raise TypeError("prefix-preserving fallback")

        async def close(self) -> None:
            return None

    runtime = GraphRuntimeService(app=_PrefixPreservingStateApp())

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_prefix_preservation",
            query="Why is fallback preserving event prefix?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status is GraphRunStatus.FAILED
    assert result.current_phase is GraphPhase.PLANNING
    assert [type(event).__name__ for event in result.events] == [
        "RunStartedEvent",
        "PhaseEvent",
        "RunFailedEvent",
    ]
    assert result.events[-1].sequence == 2
    assert result.context == {}
    assert isinstance(result.error, RunError)
    assert dict(result.error.details) == {
        "stage": "result_conversion",
        "exception_type": "TypeError",
        "preserved_event_count": 2,
        "dropped_event_count": 1,
        "first_invalid_event_index": 2,
        "first_invalid_event_type": "str",
        "first_invalid_event_error": "ValidationError",
        "context_sanitized": True,
        "context_preserved_key_count": 0,
        "context_dropped_path_count": 1,
        "context_dropped_paths": ("bad",),
    }


@pytest.mark.asyncio
async def test_result_fallback_salvages_valid_context_keys() -> None:
    from vestry.orchestrator.langgraph.state import build_initial_state
    from vestry.orchestrator.langgraph.types import (
        GraphPhase,
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    class _ContextSalvageCompiledGraph:
        def __init__(self, provider: ResolvedProvider) -> None:
            self._provider = provider

        async def ainvoke(self, _state):
            return {
                "provider": self._provider,
                "current_phase": GraphPhase.PLANNING,
                "phase_history": [GraphPhase.BOOTSTRAP, GraphPhase.PLANNING],
                "events": [
                    RunStartedEvent(
                        run_id="run_context_salvage",
                        sequence=0,
                        graph="vestry_langgraph",
                        input="Check context salvage",
                    )
                ],
                "context": {
                    "safe_scalar": 8.4,
                    "nested": {"keep": "ok", "drop": object()},
                    "drop_root": object(),
                },
            }

    class _ContextSalvageStateApp:
        def __init__(self) -> None:
            self.provider = ResolvedProvider(
                name=ProviderName.XAI,
                model="grok-test",
                client=_DummyClient("xai"),
                capabilities=ProviderCapabilities(
                    supports_request_metadata=False,
                    supports_reasoning_encryption=True,
                    supports_non_streaming=True,
                    supports_tool_resumption=True,
                ),
            )

        def build_initial_state(self, request):
            return build_initial_state(request, self.provider)

        def compile(self):
            return _ContextSalvageCompiledGraph(self.provider)

        def to_result(self, _state):
            raise TypeError("context salvage fallback")

        async def close(self) -> None:
            return None

    runtime = GraphRuntimeService(app=_ContextSalvageStateApp())

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_context_salvage",
            query="Why is fallback salvaging valid context keys?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status is GraphRunStatus.FAILED
    assert result.current_phase is GraphPhase.PLANNING
    assert result.context == {
        "safe_scalar": 8.4,
        "nested": {"keep": "ok"},
    }
    assert [type(event).__name__ for event in result.events] == [
        "RunStartedEvent",
        "RunFailedEvent",
    ]
    assert dict(result.error.details) == {
        "stage": "result_conversion",
        "exception_type": "TypeError",
        "context_sanitized": True,
        "context_preserved_key_count": 2,
        "context_dropped_path_count": 2,
        "context_dropped_paths": ("nested.drop", "drop_root"),
    }


@pytest.mark.asyncio
async def test_result_fallback_replaces_prior_terminal_events() -> None:
    from vestry.orchestrator.langgraph.state import build_initial_state
    from vestry.orchestrator.langgraph.types import (
        GraphPhase,
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    _, completed_answer = _compile_answer(
        run_id="run_terminal_replacement",
        markdown="This completed event should be replaced.",
    )

    class _TerminalEventCompiledGraph:
        def __init__(self, provider: ResolvedProvider) -> None:
            self._provider = provider

        async def ainvoke(self, _state):
            return {
                "provider": self._provider,
                "current_phase": GraphPhase.PLANNING,
                "phase_history": [GraphPhase.BOOTSTRAP, GraphPhase.PLANNING],
                "events": [
                    RunStartedEvent(
                        run_id="run_terminal_replacement",
                        sequence=0,
                        graph="vestry_langgraph",
                        input="Check fallback",
                    ),
                    PhaseEvent(
                        run_id="run_terminal_replacement",
                        sequence=1,
                        node="planning",
                        phase="planning",
                        status="started",
                    ),
                    RunCompletedEvent(
                        run_id="run_terminal_replacement",
                        sequence=2,
                        output=RunOutput(
                            document=completed_answer.document,
                            attribution=completed_answer.attribution,
                        ),
                    ),
                    RunFailedEvent(
                        run_id="run_terminal_replacement",
                        sequence=3,
                        error=RunError(
                            code="OLD_FAILED",
                            message="Old terminal event",
                            retryable=False,
                        ),
                    ),
                ],
                "context": {},
            }

    class _TerminalEventStateApp:
        def __init__(self) -> None:
            self.provider = ResolvedProvider(
                name=ProviderName.XAI,
                model="grok-test",
                client=_DummyClient("xai"),
                capabilities=ProviderCapabilities(
                    supports_request_metadata=False,
                    supports_reasoning_encryption=True,
                    supports_non_streaming=True,
                    supports_tool_resumption=True,
                ),
            )

        def build_initial_state(self, request):
            return build_initial_state(request, self.provider)

        def compile(self):
            return _TerminalEventCompiledGraph(self.provider)

        def to_result(self, _state):
            raise TypeError("terminal event replacement fallback")

        async def close(self) -> None:
            return None

    runtime = GraphRuntimeService(app=_TerminalEventStateApp())

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_terminal_replacement",
            query="Why is fallback replacing terminal events?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status is GraphRunStatus.FAILED
    assert [type(event).__name__ for event in result.events] == [
        "RunStartedEvent",
        "PhaseEvent",
        "RunFailedEvent",
    ]
    terminal_events = [
        event
        for event in result.events
        if isinstance(event, (RunCompletedEvent, RunFailedEvent))
    ]
    assert len(terminal_events) == 1
    assert isinstance(result.events[-1], RunFailedEvent)
    assert result.events[-1].error.code == "GRAPH_RESULT_CONVERSION_FAILED"
    assert dict(result.error.details)["stripped_terminal_event_count"] == 2


@pytest.mark.asyncio
async def test_result_fallback_rejects_sequence_only_objects() -> None:
    from vestry.orchestrator.langgraph.state import build_initial_state
    from vestry.orchestrator.langgraph.types import (
        GraphPhase,
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    class _SequenceOnlyEvent:
        def __init__(self, sequence: int) -> None:
            self.sequence = sequence

    class _SequenceOnlyCompiledGraph:
        def __init__(self, provider: ResolvedProvider) -> None:
            self._provider = provider

        async def ainvoke(self, _state):
            return {
                "provider": self._provider,
                "current_phase": GraphPhase.PLANNING,
                "phase_history": [GraphPhase.BOOTSTRAP, GraphPhase.PLANNING],
                "events": [_SequenceOnlyEvent(sequence=7)],
                "context": {},
            }

    class _SequenceOnlyStateApp:
        def __init__(self) -> None:
            self.provider = ResolvedProvider(
                name=ProviderName.XAI,
                model="grok-test",
                client=_DummyClient("xai"),
                capabilities=ProviderCapabilities(
                    supports_request_metadata=False,
                    supports_reasoning_encryption=True,
                    supports_non_streaming=True,
                    supports_tool_resumption=True,
                ),
            )

        def build_initial_state(self, request):
            return build_initial_state(request, self.provider)

        def compile(self):
            return _SequenceOnlyCompiledGraph(self.provider)

        def to_result(self, _state):
            raise TypeError("sequence-only event fallback")

        async def close(self) -> None:
            return None

    runtime = GraphRuntimeService(app=_SequenceOnlyStateApp())

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_sequence_only_event",
            query="Why is fallback rejecting sequence-only objects?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status is GraphRunStatus.FAILED
    assert len(result.events) == 1
    assert isinstance(result.events[0], RunFailedEvent)
    assert result.events[0].sequence == 0
    assert result.events[0].error.code == "GRAPH_RESULT_CONVERSION_FAILED"


@pytest.mark.asyncio
async def test_graph_runtime_fails_when_graph_invocation_raises() -> None:
    from vestry.orchestrator.langgraph.state import build_initial_state
    from vestry.orchestrator.langgraph.types import (
        GraphRunStatus,
        ProviderCapabilities,
        ProviderName,
        ResolvedProvider,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    class _ExplodingCompiledGraph:
        async def ainvoke(self, _state):
            raise RuntimeError("compiled graph exploded")

    class _ExplodingApp:
        def __init__(self) -> None:
            self.provider = ResolvedProvider(
                name=ProviderName.XAI,
                model="grok-test",
                client=_DummyClient("xai"),
                capabilities=ProviderCapabilities(
                    supports_request_metadata=False,
                    supports_reasoning_encryption=True,
                    supports_non_streaming=True,
                    supports_tool_resumption=True,
                ),
            )

        def build_initial_state(self, request):
            return build_initial_state(request, self.provider)

        def compile(self):
            return _ExplodingCompiledGraph()

        def to_result(self, _state):
            raise AssertionError("to_result should not be called")

        async def close(self) -> None:
            return None

    runtime = GraphRuntimeService(app=_ExplodingApp())

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_graph_invocation_failure",
            query="Why did graph invocation fail?",
            provider=ProviderName.XAI,
        )
    )

    assert result.status is GraphRunStatus.FAILED
    assert result.provider is not None
    assert result.provider.name is ProviderName.XAI
    assert result.output is None
    assert isinstance(result.error, RunError)
    assert result.error.code == "GRAPH_INVOCATION_FAILED"
    assert dict(result.error.details) == {
        "stage": "graph_invocation",
        "exception_type": "RuntimeError",
    }
    assert len(result.events) == 1
    assert isinstance(result.events[-1], RunFailedEvent)
    assert result.events[-1].error.code == "GRAPH_INVOCATION_FAILED"


@pytest.mark.asyncio
async def test_run_started_event_uses_compiled_graph_identity() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices, LangGraphApp
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    attribution_snapshot, attributed_answer = _compile_answer(
        run_id="run_graph_identity",
        markdown="Runway is stable.",
    )

    async def _synthesis(_context):
        return GraphNodeResult(
            draft_markdown="Runway is stable.",
            attribution_snapshot=attribution_snapshot,
            attributed_answer=attributed_answer,
        )

    app = LangGraphApp(
        graph_name="compiled_graph_identity",
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=_empty_node,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient("xai"),
            gemini_factory=lambda: _DummyClient("gemini"),
        ),
    )
    runtime = GraphRuntimeService(app=app)

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_graph_identity",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
            graph_name="request_graph_identity",
        )
    )

    assert isinstance(result.events[0], RunStartedEvent)
    assert result.events[0].graph == "compiled_graph_identity"
    assert result.events[0].graph != result.request.graph_name
