from __future__ import annotations

import asyncio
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
from vestry.runtime.retrieval.types import (
    RetrievalState,
    SelectedContext,
    SelectedContextItem,
)


@pytest.mark.asyncio
async def test_current_turn_sources_persist_concurrently_before_one_ingest() -> None:
    run = AttributionRun.open(run_id="run-current-sources", session_id="session")
    sources = current_turn_evidence_sources(
        query="Keep HKD 1,250 available.",
        reporting_currency="HKD",
        ledger_id="ledger",
        retrieval_state=RetrievalState(
            selected_context=SelectedContext(
                query="Keep HKD 1,250 available.",
                items=(
                    SelectedContextItem(
                        item_id="dream-profile",
                        source="memory",
                        item_kind="dream_financial_profile",
                        title="Dream profile",
                        content="Emergency reserve is HKD 5,000.",
                        provenance_id="dream-profile-current",
                    ),
                ),
            )
        ),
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

    assert len(results) == len(sources) == 3
    assert {item.tool_name for item in run.freeze().evidence} == {
        "user_input",
        "dream_profile_context",
        "automation_trigger",
    }
