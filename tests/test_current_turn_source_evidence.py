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
@pytest.mark.parametrize("resume_kind", ["tool_permission_resume", "intent_resume"])
async def test_prefetched_goal_uses_registered_contract_and_refreshes_resume(
    monkeypatch,
    resume_kind,
):
    from tests.test_loop_execution import _execution_context
    from vestry.attribution.scope import scope_payload_with_fingerprint
    from vestry.orchestrator.prompts.system import build_unified_system_prompt
    from vestry.orchestrator.tool_contract import (
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.orchestrator.tool_pool import (
        ToolRegistry,
        compile_tool_execution_snapshot,
    )
    from vestry.orchestrator.tools.evidence import _evidence_spec_for_tool
    from vestry.orchestrator.tools.spec import _results_spec_for
    from vestry.runtime.loop import execution
    from vestry.runtime.loop.context import TurnContextSnapshot

    calls = []
    proofs = []

    async def read(arguments):
        calls.append(arguments)
        return {
            "as_of": "2026-09-28",
            "total": 1,
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": "ledger",
                    "as_of": "2026-09-28",
                    "reporting_currency": "HKD",
                    "timezone": "Asia/Hong_Kong",
                    "tool_name": "goal_portfolio_read",
                    "arguments": arguments,
                }
            ),
            "goals": [
                {
                    "id": "goal",
                    "lifecycle_state": "active",
                    "definition": {
                        "id": f"revision-{len(calls)}",
                        "revision_number": len(calls),
                        "title": "Emergency fund",
                        "priority": "high",
                        "factors": [],
                        "funding_plan": {
                            "target_amount": str(len(calls) * 1000000),
                            "currency": "HKD",
                        },
                    },
                    "assessment": None,
                    "funding": None,
                }
            ],
        }

    async def persist(_self, snapshot):
        proofs.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    monkeypatch.setattr(execution._SourceSnapshotRepository, "persist", persist)
    tool = ToolDef(
        name="goal_portfolio_read",
        handler=read,
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        display=ToolDisplaySpec(capability_kind="read"),
        evidence=_evidence_spec_for_tool("goal_portfolio_read"),
        results=_results_spec_for("goal_portfolio_read"),
    )
    executor = execution.AgentTurnExecutor(
        tool_registry=compile_tool_execution_snapshot(ToolRegistry((tool,))),
        system_prompt_builder=build_unified_system_prompt,
    )
    context = _execution_context(query="Check goals")
    admitted = await executor._prepare_admitted_turn(
        context=context,
        turn_context=TurnContextSnapshot.from_turn_request(context.request),
    )
    first = await executor._prepare_attribution(context=context, admitted=admitted)
    assert "Emergency fund" in admitted.system_prompt
    assert "1,000,000" in first.initial_evidence_catalog
    assert len(calls) == len(proofs) == 1
    assert proofs[0].canonical_arguments == {"lifecycle_states": ["active", "paused"]}
    assert any(
        e.source_authority == "current_run_live"
        for e in first.initial_snapshot.evidence
    )
    assert all(
        e.metadata["source_content_hash"] == proofs[0].payload_hash
        for e in first.initial_snapshot.evidence
    )

    original_items = [
        {"role": "system", "content": admitted.system_prompt},
        {"role": "user", "content": "Check goals"},
    ]
    context = replace(
        context,
        request=replace(
            context.request,
            metadata={
                **dict(context.request.metadata),
                resume_kind: {
                    "attribution_snapshot": first.initial_snapshot.model_dump(
                        mode="json"
                    ),
                    "prepared_outputs": original_items,
                },
            },
        ),
    )
    resumed = await executor._prepare_admitted_turn(
        context=context,
        turn_context=TurnContextSnapshot.from_turn_request(context.request),
    )
    second = await executor._prepare_attribution(context=context, admitted=resumed)
    loop_input = await executor._build_loop_input(
        context=context,
        admitted=resumed,
        attribution=second,
        activity=None,
    )
    assert len(calls) == len(proofs) == 2
    assert proofs[0].call_id != proofs[1].call_id
    assert "2,000,000" in second.initial_evidence_catalog
    assert "1,000,000" not in second.initial_evidence_catalog
    assert loop_input.items[1]["content"] == second.initial_evidence_catalog
    assert {e.origin_call_id for e in second.initial_snapshot.evidence} == {
        proofs[0].call_id,
        proofs[1].call_id,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("restricted", [True, False])
async def test_goal_prefetch_respects_registered_tool_admission(restricted):
    from tests.test_loop_execution import _execution_context
    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
    from vestry.orchestrator.tool_pool import (
        ToolPoolRequest,
        ToolRegistry,
        compile_tool_execution_snapshot,
    )
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.execution import AgentTurnExecutor

    async def forbidden_read(_arguments):
        pytest.fail("Goal read outside the registered tool admission")

    registry = compile_tool_execution_snapshot(
        ToolRegistry(
            (
                ToolDef(
                    name="goal_portfolio_read",
                    handler=forbidden_read,
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    display=ToolDisplaySpec(capability_kind="read"),
                ),
            )
        ),
        ToolPoolRequest(
            enabled_tool_names=frozenset({"quant_get_balance"})
            if restricted
            else frozenset(),
            disabled_tool_names=frozenset()
            if restricted
            else frozenset({"goal_portfolio_read"}),
        ),
    )
    executor = AgentTurnExecutor(
        tool_registry=registry, system_prompt_builder=lambda **_: ""
    )
    context = _execution_context(query="Check balance")
    prepared = await executor._prepare_dependencies(
        context=context,
        turn_context=TurnContextSnapshot.from_turn_request(context.request),
    )
    assert prepared.goal_source is None
