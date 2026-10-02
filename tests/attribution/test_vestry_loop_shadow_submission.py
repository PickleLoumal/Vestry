from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.evaluation import aggregate_shadow_evaluation
from vestry.attribution.run import AttributionRun
from vestry.runtime import RunOutput
from vestry.runtime.loop import VestryLoop
from vestry.runtime.loop.models import TurnOutcome, TurnRequest, TurnStatus
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)


class _ProviderClient:
    enabled = True


class _Registry:
    async def close(self) -> None:
        return None


class _Runner:
    def __init__(self) -> None:
        self.inputs = []

    def submit(self, evaluation):
        self.inputs.append(evaluation)

        async def _done():
            return aggregate_shadow_evaluation(evaluation)

        return asyncio.create_task(_done())


def _completed_outcome() -> TurnOutcome:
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
        raw_markdown=f"Balance is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    request = TurnRequest(
        run_id="run-shadow",
        query="What is my balance?",
        provider=ProviderName.GLM,
    )
    provider = ResolvedProvider(
        name=ProviderName.GLM,
        model="glm-5.2",
        client=_ProviderClient(),
        capabilities=ProviderCapabilities(
            supports_request_metadata=True,
            supports_reasoning_encryption=False,
            supports_non_streaming=True,
            supports_tool_resumption=True,
        ),
    )
    final_identity = {
        "response_id": None,
        "item_id": f"{request.run_id}:assistant",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }
    return TurnOutcome(
        request=request,
        provider=provider,
        status=TurnStatus.COMPLETED,
        events=(),
        output=RunOutput(
            document=answer.document,
            attribution=answer.attribution,
            provider_model="glm-5.2",
        ),
        final_response_identity=final_identity,
    )


@pytest.mark.asyncio
async def test_completed_turn_runs_shadow_evaluation_when_scheduler_dispatches() -> (
    None
):
    runner = _Runner()
    loop = VestryLoop(
        services=None,  # type: ignore[arg-type]
        provider_registry=_Registry(),  # type: ignore[arg-type]
        shadow_evaluation_runner=runner,  # type: ignore[arg-type]
    )
    outcome = _completed_outcome()

    await loop.run_shadow_evaluation(outcome)

    assert len(runner.inputs) == 1
    assert runner.inputs[0].graph.graph_hash == outcome.output.attribution.graph_hash
    assert runner.inputs[0].tags == {"provider": "glm", "model": "glm-5.2"}
    await loop.close()
    assert not loop._shadow_tasks


@pytest.mark.asyncio
async def test_close_drains_shadow_work_before_provider_registry() -> None:
    trace: list[str] = []
    started = asyncio.Event()
    release = asyncio.Event()

    class _OrderedRegistry:
        close_calls = 0

        async def close(self) -> None:
            self.close_calls += 1
            trace.append("provider_closed")

    class _BlockingRunner:
        def submit(self, evaluation) -> asyncio.Task[object]:
            async def _run() -> object:
                trace.append("shadow_started")
                started.set()
                await release.wait()
                trace.append("shadow_finished")
                return aggregate_shadow_evaluation(evaluation)

            return asyncio.create_task(_run())

    registry = _OrderedRegistry()
    loop = VestryLoop(
        services=None,  # type: ignore[arg-type]
        provider_registry=registry,  # type: ignore[arg-type]
        shadow_evaluation_runner=_BlockingRunner(),  # type: ignore[arg-type]
    )
    shadow_task = asyncio.create_task(loop.run_shadow_evaluation(_completed_outcome()))
    await started.wait()

    close_task = asyncio.create_task(loop.close())
    await asyncio.sleep(0)

    assert not close_task.done()
    assert trace == ["shadow_started"]

    release.set()
    await asyncio.gather(shadow_task, close_task)
    await loop.close()

    assert trace == ["shadow_started", "shadow_finished", "provider_closed"]
    assert registry.close_calls == 1
    assert not loop._shadow_tasks
