"""Verify that `_finalize_node` burst-emits the buffered AnswerDelta chunks
in order, immediately before `RunCompletedEvent`."""

from __future__ import annotations

from typing import Any

import pytest

from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    ArtifactPayload,
    RunCompletedEvent,
    VerificationEvent,
)


class _DummyClient:
    enabled = True

    async def close(self) -> None:
        return None

    async def create(self, **_: Any) -> dict[str, Any]:
        return {"label": "dummy"}


@pytest.mark.asyncio
async def test_finalize_emits_buffered_chunks_in_order_before_completed() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import (
        GraphNodeResult,
        ProviderName,
        VerificationRecord,
    )
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    chunks = ("first ", "second ", "third.")

    async def _synthesis(_context):
        return GraphNodeResult(
            pending_answer_chunks=chunks,
            final_answer=AnswerPayload(format="markdown", text="".join(chunks)),
        )

    async def _verification(_context):
        return GraphNodeResult(
            verification=VerificationRecord(
                verifier="guardian",
                status="passed",
                summary="No facts; trivially passes.",
                claims=(),
                issues=(),
            )
        )

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty_node,
            retrieval=_empty_node,
            tool_execution=_empty_node,
            synthesis=_synthesis,
            verification=_verification,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=lambda: _DummyClient(),
            gemini_factory=lambda: _DummyClient(),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_finalize_burst",
            query="How healthy is my runway?",
            provider=ProviderName.XAI,
        )
    )

    answer_deltas = [e for e in result.events if isinstance(e, AnswerDeltaEvent)]
    completed = [e for e in result.events if isinstance(e, RunCompletedEvent)]
    verifications = [e for e in result.events if isinstance(e, VerificationEvent)]

    assert [e.delta for e in answer_deltas] == list(chunks)
    assert len(completed) == 1
    completed_seq = completed[0].sequence

    # All AnswerDelta sequences must come AFTER verification but BEFORE completed.
    if verifications:
        last_verif_seq = verifications[-1].sequence
        assert all(e.sequence > last_verif_seq for e in answer_deltas)
    assert all(e.sequence < completed_seq for e in answer_deltas)

    # AnswerDelta sequences must be strictly monotonic in chunk order.
    seqs = [e.sequence for e in answer_deltas]
    assert seqs == sorted(seqs)


@pytest.mark.asyncio
async def test_finalize_inherits_transient_answer_visibility() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    transient_text = (
        "Please review and approve the pending request before we continue."
    )

    async def _synthesis(_context):
        return GraphNodeResult(
            pending_answer_chunks=(transient_text,),
            final_answer=AnswerPayload(
                format="markdown",
                text=transient_text,
                visibility="transient",
            ),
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
            xai_factory=lambda: _DummyClient(),
            gemini_factory=lambda: _DummyClient(),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_transient_finalize",
            query="continue",
            provider=ProviderName.XAI,
        )
    )

    answer_deltas = [e for e in result.events if isinstance(e, AnswerDeltaEvent)]
    completed = [e for e in result.events if isinstance(e, RunCompletedEvent)]

    assert [e.visibility for e in answer_deltas] == ["transient"]
    assert len(completed) == 1
    assert completed[0].output.answer.visibility == "transient"


@pytest.mark.asyncio
async def test_finalize_falls_back_to_final_answer_when_no_pending_chunks() -> None:
    """If a node already provided final_answer but no pending_answer_chunks,
    finalize must still produce a clean RunCompletedEvent with that answer."""

    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    async def _synthesis(_context):
        return GraphNodeResult(
            final_answer=AnswerPayload(format="markdown", text="Already complete."),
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
            xai_factory=lambda: _DummyClient(),
            gemini_factory=lambda: _DummyClient(),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_no_pending",
            query="ping",
            provider=ProviderName.XAI,
        )
    )

    answer_deltas = [e for e in result.events if isinstance(e, AnswerDeltaEvent)]
    completed = [e for e in result.events if isinstance(e, RunCompletedEvent)]

    # No pending → no burst is required, but final answer must still be in output.
    assert answer_deltas == []
    assert len(completed) == 1
    assert completed[0].output.answer.text == "Already complete."


@pytest.mark.asyncio
async def test_finalize_does_not_inject_inline_artifact_tokens() -> None:
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import GraphNodeResult, ProviderName
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty_node(_context):
        return GraphNodeResult()

    artifact = ArtifactPayload(
        artifact_id="travel_table",
        kind="table",
        title="Travel budget affordability",
        mime_type="application/vnd.vestry.table+json",
        data={"columns": [], "rows": []},
        provenance_ids=(),
        metadata={"inline": True},
    )

    async def _synthesis(_context):
        return GraphNodeResult(
            final_answer=AnswerPayload(
                format="markdown",
                text="Use the recommended travel cap.",
            ),
            artifacts=(artifact,),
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
            xai_factory=lambda: _DummyClient(),
            gemini_factory=lambda: _DummyClient(),
        ),
    )

    result = await runtime.invoke(
        GraphRunRequest(
            run_id="run_artifact_not_injected",
            query="plan trip",
            provider=ProviderName.XAI,
        )
    )

    completed = [e for e in result.events if isinstance(e, RunCompletedEvent)]

    assert len(completed) == 1
    assert completed[0].output.answer.text == "Use the recommended travel cap."
    assert "{{ARTIFACT:travel_table}}" not in completed[0].output.answer.text
    assert completed[0].output.artifacts[0].artifact_id == "travel_table"
