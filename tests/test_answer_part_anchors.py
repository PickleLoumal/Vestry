"""Canonical answer-part anchor parsing and replay contracts."""

import re

import pytest

from vestry.runtime.answer_parts import (
    ProposalAnchorInvariantError,
    analysis_parts_from_markdown,
    validate_proposal_anchor_invariants,
)
from vestry.runtime.chat_service import _analysis_parts_from_markdown


def test_analysis_parts_preserve_text_artifact_and_proposal_anchor_order() -> None:
    assert _analysis_parts_from_markdown(
        "Please review below.\n\n"
        "{{ARTIFACT:travel-table}}\n\n"
        "{{PROPOSAL:proposal-group-1}}\n\n"
        "Continue after approval."
    ) == [
        {"type": "text", "text": "Please review below.\n\n"},
        {"type": "artifact_ref", "artifact_id": "travel-table"},
        {"type": "text", "text": "\n\n"},
        {"type": "proposal_ref", "group_id": "proposal-group-1"},
        {"type": "text", "text": "\n\nContinue after approval."},
    ]


def test_analysis_parts_preserve_fullwidth_anchor_syntax() -> None:
    assert _analysis_parts_from_markdown(
        "Before.\uff5b\uff5b PROPOSAL\uff1aproposal-group-2 "
        "\uff5d\uff5dAfter."
    ) == [
        {"type": "text", "text": "Before."},
        {"type": "proposal_ref", "group_id": "proposal-group-2"},
        {"type": "text", "text": "After."},
    ]


def test_proposal_anchor_invariant_accepts_exactly_one_known_reference() -> None:
    parts = analysis_parts_from_markdown(
        "Before. {{PROPOSAL:proposal-group-1}} After."
    )

    validate_proposal_anchor_invariants(
        parts,
        expected_group_ids=("proposal-group-1",),
    )


@pytest.mark.parametrize(
    ("markdown", "expected_group_ids", "error_fragment"),
    [
        ("No proposal anchor.", ("proposal-group-1",), "missing=['proposal-group-1']"),
        (
            "{{PROPOSAL:proposal-group-1}}{{PROPOSAL:proposal-group-1}}",
            ("proposal-group-1",),
            "duplicate=['proposal-group-1']",
        ),
        (
            "{{PROPOSAL:proposal-group-unknown}}",
            (),
            "unknown=['proposal-group-unknown']",
        ),
    ],
)
def test_proposal_anchor_invariant_fails_loud_for_invalid_v2_parts(
    markdown: str,
    expected_group_ids: tuple[str, ...],
    error_fragment: str,
) -> None:
    with pytest.raises(ProposalAnchorInvariantError, match=re.escape(error_fragment)):
        validate_proposal_anchor_invariants(
            analysis_parts_from_markdown(markdown),
            expected_group_ids=expected_group_ids,
        )


async def _run_graph_with_proposal_answer(answer_text: str):
    from vestry.orchestrator.langgraph.graph import GraphNodeServices
    from vestry.orchestrator.langgraph.providers.base import (
        ProviderDefaults,
        ProviderRegistry,
    )
    from vestry.orchestrator.langgraph.types import (
        GraphNodeResult,
        ProviderName,
        ToolResultRecord,
    )
    from vestry.runtime import AnswerPayload
    from vestry.runtime.graph_service import GraphRunRequest, GraphRuntimeService

    async def _empty(_context):
        return GraphNodeResult()

    async def _tool_execution(_context):
        return GraphNodeResult(
            tool_results=(
                ToolResultRecord(
                    call_id="call-proposal-1",
                    tool_name="propose_goal_change",
                    status="success",
                    output={
                        "proposal_group": {"group_id": "proposal-group-1"},
                        "answer_token": "{{PROPOSAL:proposal-group-1}}",
                    },
                ),
            )
        )

    async def _synthesis(_context):
        return GraphNodeResult(
            final_answer=AnswerPayload(text=answer_text),
            answer_chunks=(answer_text,),
        )

    class _Client:
        enabled = True

        async def close(self) -> None:
            return None

    runtime = GraphRuntimeService(
        node_services=GraphNodeServices(
            planning=_empty,
            retrieval=_empty,
            tool_execution=_tool_execution,
            synthesis=_synthesis,
            verification=_empty,
        ),
        provider_registry=ProviderRegistry(
            defaults=ProviderDefaults(
                default_provider=ProviderName.XAI,
                xai_model="grok-test",
                gemini_model="gemini-test",
            ),
            xai_factory=_Client,
            gemini_factory=_Client,
        ),
    )
    return await runtime.invoke(
        GraphRunRequest(
            run_id="run-proposal-anchor",
            query="Prepare a proposal",
            provider=ProviderName.XAI,
        )
    )


@pytest.mark.asyncio
async def test_v2_graph_run_publishes_canonical_proposal_parts() -> None:
    result = await _run_graph_with_proposal_answer(
        "Review below. {{PROPOSAL:proposal-group-1}} Continue after approval."
    )

    assert result.status.value == "completed"
    assert result.output is not None
    assert [part.model_dump(mode="json") for part in result.output.parts] == [
        {"type": "text", "text": "Review below. "},
        {"type": "proposal_ref", "group_id": "proposal-group-1"},
        {"type": "text", "text": " Continue after approval."},
    ]


@pytest.mark.asyncio
async def test_v2_graph_run_fails_loud_when_proposal_anchor_is_missing() -> None:
    result = await _run_graph_with_proposal_answer("Review the proposal below.")

    assert result.status.value == "failed"
    assert result.output is None
    assert result.error is not None
    assert result.error.code == "FINALIZE_FAILED"
    assert "missing=['proposal-group-1']" in result.error.message
