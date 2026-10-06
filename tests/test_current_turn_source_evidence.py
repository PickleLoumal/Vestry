from __future__ import annotations

import asyncio
from dataclasses import replace
from decimal import Decimal

import pytest

from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import (
    ToolResultProofPersistenceResult,
    ToolResultSnapshot,
)
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.runtime.loop.source_evidence import (
    current_turn_evidence_sources,
    persist_and_ingest_current_turn_evidence,
)


@pytest.mark.asyncio
async def test_current_turn_sources_persist_concurrently_before_one_ingest() -> None:
    run = AttributionRun.open(run_id="run-current-sources", session_id="session")
    sources = current_turn_evidence_sources(
        query="Keep HKD 1,250 available.",
        reporting_currency="HKD",
        ledger_id="ledger",
        automation_trigger_evidence=(
            EvidenceObservation(
                source="ledger",
                kind="metric",
                label="Trigger amount",
                display_value="HKD 80.00",
                locator="trigger.amount",
                numeric_value=Decimal("80.00"),
                unit="currency",
                currency="HKD",
            ),
        ),
    )
    expected_call_ids = {source.call_id for source in sources}
    started: set[str] = set()
    completed: set[str] = set()
    all_started = asyncio.Event()
    releases = {call_id: asyncio.Event() for call_id in expected_call_ids}

    async def persist_snapshot(
        snapshot: ToolResultSnapshot,
    ) -> ToolResultProofPersistenceResult:
        started.add(snapshot.call_id)
        if started == expected_call_ids:
            all_started.set()
        await releases[snapshot.call_id].wait()
        completed.add(snapshot.call_id)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    persistence = asyncio.create_task(
        persist_and_ingest_current_turn_evidence(
            attribution_run=run,
            user_id="user",
            ledger_id="ledger",
            sources=sources,
            snapshot_sink=persist_snapshot,
        )
    )
    await asyncio.wait_for(all_started.wait(), timeout=1.0)
    first_call_id = next(iter(expected_call_ids))
    releases[first_call_id].set()
    while first_call_id not in completed:
        await asyncio.sleep(0)
    assert run.freeze().evidence == ()

    for release in releases.values():
        release.set()
    results = await persistence

    assert len(results) == len(sources) == 2
    assert {item.tool_name for item in run.freeze().evidence} == {
        "user_input",
        "automation_trigger",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "resume_kind", [None, "tool_permission_resume", "intent_resume"]
)
async def test_goal_reads_are_on_demand_even_when_registered(resume_kind):
    from tests.test_loop_execution import _execution_context
    from vestry.orchestrator.prompts.system import build_unified_system_prompt
    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
    from vestry.orchestrator.tool_pool import (
        ToolRegistry,
        compile_tool_execution_snapshot,
    )
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.execution import AgentTurnExecutor

    async def read(_arguments):
        pytest.fail("Context assembly must not read a Goal without a tool call")

    tool = ToolDef(
        name="goal_portfolio_read",
        handler=read,
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        display=ToolDisplaySpec(capability_kind="read"),
    )
    executor = AgentTurnExecutor(
        tool_registry=compile_tool_execution_snapshot(ToolRegistry((tool,))),
        system_prompt_builder=build_unified_system_prompt,
    )
    context = _execution_context(query="Check goals")
    if resume_kind:
        context = replace(
            context,
            request=replace(
                context.request,
                metadata={
                    **dict(context.request.metadata),
                    resume_kind: {"prepared_outputs": []},
                },
            ),
        )
    admitted = await executor._prepare_admitted_turn(
        context=context,
        turn_context=TurnContextSnapshot.from_turn_request(context.request),
    )
    assert "Monitoring Goals" not in admitted.system_prompt
    assert admitted.tool_registry.get_handler("goal_portfolio_read") is read
