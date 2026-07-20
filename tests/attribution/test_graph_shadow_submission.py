from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime import RunOutput
from vestry.runtime.graph_service import GraphRuntimeService


class _ProviderClient:
    enabled = True

    async def close(self) -> None:
        return None


class _App:
    async def close(self) -> None:
        return None


class _Runner:
    def __init__(self) -> None:
        self.inputs = []

    def submit(self, evaluation):
        self.inputs.append(evaluation)

        async def _done():
            return None

        return asyncio.create_task(_done())


def _completed_result() -> GraphRunResult:
    run = AttributionRun.open(run_id="run-shadow", session_id="session-shadow")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="accounts/a/balance",
            )
        ],
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Balance is [value:{handle.alias}].",
        evidence=run.freeze(),
    )
    request = GraphRunRequest(
        run_id="run-shadow",
        query="What is my balance?",
        provider=ProviderName.XAI,
    )
    provider = ResolvedProvider(
        name=ProviderName.XAI,
        model="model-a",
        client=_ProviderClient(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=True,
            supports_reasoning_encryption=False,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )
    return GraphRunResult(
        request=request,
        provider=provider,
        status=GraphRunStatus.COMPLETED,
        phase_history=(),
        events=(),
        context={},
        output=RunOutput(
            document=answer.document,
            attribution=answer.attribution,
            provider_model="model-a",
        ),
    )


@pytest.mark.asyncio
async def test_completed_run_submits_shadow_evaluation_without_awaiting_it() -> None:
    runner = _Runner()
    service = GraphRuntimeService(app=_App(), shadow_evaluation_runner=runner)
    result = _completed_result()

    service._submit_shadow_evaluation(result)

    assert len(runner.inputs) == 1
    assert runner.inputs[0].graph.graph_hash == result.output.attribution.graph_hash
    assert runner.inputs[0].tags == {"provider": "xai", "model": "model-a"}
    await service.close()
    assert not service._shadow_tasks
