"""Producer evidence must expose the same authoring identity in every view."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from tests.support.responses import assistant_message_events
from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec
from vestry.orchestrator.tool_result_store import prepare_tool_result


@pytest.mark.asyncio
async def test_category_facts_keep_distinct_identity_for_duplicate_leaf_names():
    from tests.vql.test_native_projection import project_source, rows

    source = {
        "ledger_id": "ledger-1",
        "source_revision": "revision-1",
        "total": 2,
        "items": [
            {
                "id": key,
                "name": "Other",
                "full_path": f"{parent} / Other",
                "type": "expense",
                "parent_id": parent,
                "transaction_count": 2,
                "depth": 1,
                "sort_order": 0,
            }
            for key, parent in (("cat-a", "Dining"), ("cat-b", "Travel"))
        ],
    }
    _bundle, snapshot, model = await project_source("category", ["default"], source)
    fields = rows(model, "default")
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    for index, row in enumerate(fields):
        for field in ("name", "full_path", "transaction_count"):
            evidence = refs.evidence_for_authoring_reference(row[field]["ref"])
            assert evidence.locator == f"sources.0.data.items.{index}.{field}"
            assert (
                evidence.metadata["authoring_record"]["record_id"]
                == source["items"][index]["id"]
            )
            assert "value_marker" not in row[field]
    assert fields[0]["name"]["ref"] != fields[1]["name"]["ref"]


@pytest.mark.asyncio
async def test_upcoming_occurrence_context_is_lossless_and_keeps_independent_sources():
    from copy import deepcopy

    from tests.vql.test_native_projection import project_source, rows

    obligations = [
        {
            "source_type": "subscription",
            "source_id": source_id,
            "occurrence_key": f"{source_id}:{due_date}",
            "name": "Shared label",
            "account_id": "shared-account",
            "account_name": "Shared account",
            "currency": "HKD",
            "amount": "100.00",
            "payment_effect": "debt_charge",
            "due_date": due_date,
            "status": "upcoming",
            "detail_snapshot": {"frequency": "monthly", "auto_post": auto_post},
        }
        for source_id, due_date, auto_post in (
            ("sub-a", "2026-10-20", False),
            ("sub-a", "2026-11-20", False),
            ("sub-b", "2026-11-20", False),
            ("sub-a", "2026-12-20", True),
        )
    ]
    source = {
        "obligations": obligations,
        "count": len(obligations),
        "query_scope": {"as_of": "2026-10-13", "horizon_date": "2026-12-31"},
    }
    before = deepcopy(source)
    _bundle, snapshot, model = await project_source(
        "payment", ["default"], source, {"as_of": "2026-10-13", "horizon_days": 90}
    )
    fields = rows(model, "default")
    assert len(fields) == 4
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    for index, row in enumerate(fields):
        for field in ("name", "amount", "due_date", "status"):
            evidence = refs.evidence_for_authoring_reference(row[field]["ref"])
            assert evidence.locator == f"sources.0.data.obligations.{index}.{field}"
    assert len({row["amount"]["ref"] for row in fields}) == 4
    assert source == before


def _result():
    run = AttributionRun.open(run_id="projection", session_id="session")
    handles = run.ingest_tool_result(
        call_id="result",
        tool_name="mixed_source",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Account balance",
                display_value="HKD 100.00",
                locator="balance",
                source_revision="revision-1",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope="Account A",
                    scenario_id="income_interruption",
                ),
                metadata={
                    "field_origins": [
                        {"kind": "simulation", "scenario_id": "income_interruption"}
                    ],
                    "scenario_basis": ["income_interruption"],
                },
            ),
            EvidenceDraft(
                source="web",
                kind="observation",
                label="Announcement",
                display_value="The service has reopened.",
                locator="sources.0.snippet",
                source_revision="revision-1",
                metadata={"url": "https://example.com/news"},
            ),
        ),
    )
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    by_id = {item.evidence_id: item for item in snapshot.evidence}
    output = {
        "summary_text": "Account and source observations.",
        "availability": "available",
        "evidence": [
            MaterializedToolEvidence(
                model_ref=refs.reference_for_evidence_id(handle.evidence_id),
                locator=by_id[handle.evidence_id].locator,
                handle=handle,
                item=by_id[handle.evidence_id],
            ).model_dump(mode="json")
            for handle in handles
        ],
    }
    return snapshot, output


@pytest.mark.asyncio
async def test_subscription_schedule_and_pause_relations_keep_source_refs():
    from copy import deepcopy

    from tests.vql.test_native_projection import project_source, rows

    identity = {"subscription_id": "paused-sub"}
    schedule = {
        "revision_id": "revision-1",
        "frequency": "monthly",
        "subscription_date": "2026-08-01",
        "effective_from": "2026-08-01",
        "effective_until": None,
        "timezone": "Asia/Hong_Kong",
    }
    sources = {
        "default": {
            "count": 1,
            "subscriptions": [
                {
                    "id": identity["subscription_id"],
                    "name": "Membership",
                    "amount": "100.00",
                    "currency": "HKD",
                    "active": False,
                    "frequency": "monthly",
                    "schedule": schedule,
                }
            ],
        },
        "schedule": {"items": [{**identity, **schedule}]},
        "pauses": {
            "items": [
                {
                    **identity,
                    "pause_id": "pause-1",
                    "paused_from": "2026-09-01",
                    "resumed_on": None,
                }
            ]
        },
        "bindings": {
            "items": [
                {
                    **identity,
                    "occurrence_key": "revision-1:2026-08-01",
                    "transaction_id": "tx-1",
                }
            ]
        },
    }
    fields = {
        "default": {"frequency": "subscriptions.0.schedule.frequency"},
        "schedule": {"effective_from": "items.0.effective_from"},
        "pauses": {
            "paused_from": "items.0.paused_from",
            "resumed_on": "items.0.resumed_on",
        },
        "bindings": {"transaction_id": "items.0.transaction_id"},
    }
    before = deepcopy(sources)
    for view, source in sources.items():
        bundle, snapshot, model = await project_source(
            "subscription",
            [view],
            source,
            {"as_of": "2026-10-13", "active_only": False},
        )
        (capture,) = bundle["sources"]
        assert capture["producer"] == (
            "subscriptions" if view == "default" else f"subscription.{view}"
        )
        refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
        assert "sources.0.data.subscriptions.0.frequency" not in {
            item.locator for item in snapshot.evidence
        }
        for field, path in fields[view].items():
            cell = rows(model, view)[0][field]
            evidence = refs.evidence_for_authoring_reference(cell["ref"])
            assert evidence.locator == "sources.0.data." + path
            if field == "resumed_on":
                assert evidence.literal.datatype == "null"
    assert sources == before


@pytest.mark.parametrize("view", ["full", "analysis", "evidence_only"])
def test_all_views_expose_the_same_evidence_identity_without_private_graph(view):
    snapshot, output = _result()
    before = json.dumps(output, sort_keys=True)
    result = prepare_tool_result(
        call_id="result",
        tool_name="mixed_source",
        output=output,
        tool_def=ToolDef(
            name="mixed_source",
            input_schema=None,
            handler=None,
            results=ToolResultSpec(model_view=view),
        ),
        tool_result_store=None,
        tool_runtime_state=None,
        session_id="session",
        summary="Account and source observations.",
    )
    cells = result.model_output["evidence"]
    assert cells[0]["ref"] == "v1"
    assert cells[0]["field_origins"] == [
        {"kind": "simulation", "scenario_id": "income_interruption"}
    ]
    assert cells[0]["scenario_basis"] == ["income_interruption"]
    assert cells[0]["scenario_id"] == "income_interruption"
    assert cells[0]["value_marker"] == value_anchor(
        "v1", snapshot.evidence[0].display_value
    )
    assert "value" not in cells[0]
    assert "citation_marker" not in cells[0]
    assert "formula_ref" not in cells[0]
    assert cells[1]["ref"] == "v2"
    assert cells[1]["citation_marker"] == "[cite:v2]"
    assert "value_marker" not in cells[1]
    assert cells[1]["url"] == "https://example.com/news"
    assert "evidence_id" not in json.dumps(cells)
    assert "fingerprint" not in json.dumps(cells)
    assert json.dumps(output, sort_keys=True) == before
    assert result.event_output is output
    assert len(snapshot.evidence) == 2
    from vestry.runtime.loop.evidence_catalog import format_evidence_catalog

    catalog = format_evidence_catalog(snapshot)
    assert "scenario=income_interruption" in catalog
    assert "semantic_role=observation" not in catalog


def test_projection_is_idempotent_and_preserves_unowned_evidence_payloads():
    from vestry.orchestrator.tool_result_store import project_model_output

    _, output = _result()
    projected = project_model_output(output, "full")
    assert project_model_output(projected, "full") == projected
    foreign = {"evidence": ["an attachment", {"page": 3, "text": "quoted text"}]}
    assert project_model_output(foreign, "full") == foreign


@pytest.mark.asyncio
async def test_tool_frontier_tracks_evidence_without_injecting_a_second_catalog():
    from tests.test_model_tool_loop import (
        _FakeResponsesClient,
        _runtime_tool_handler,
        _tool_snapshot,
    )
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseToolCall,
    )
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    snapshot, output = _result()
    calls = []

    @_runtime_tool_handler
    async def handler(arguments):
        calls.append(arguments)
        return output

    authored_value_1 = "[value:v1]"
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="result", tool_name="mixed_source", arguments="{}"
                ),
                ResponseCompleted(response_id="r1", usage={}),
            ],
            [
                *assistant_message_events(
                    f"Balance {authored_value_1}. News [cite:v2]."
                ),
                ResponseCompleted(response_id="r2", usage={}),
            ],
        ]
    )
    checkpoints = []

    async def capture(state):
        checkpoints.append(state)

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"mixed_source": handler}),
            attribution_snapshot_provider=lambda: snapshot,
        ).run(
            model="test",
            input=[{"role": "user", "content": "Read facts"}],
            frontier_checkpoint_sink=capture,
        )
    ]
    assert len(calls) == 1 and len(client.create_calls) == 2
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1
    assert len(client.create_calls[1]["input"]) == 1
    assert client.create_calls[1]["input"][0]["type"] == "function_call_output"
    assert set(checkpoints[0].loop_state.visible_evidence_ids) == {
        item.evidence_id for item in snapshot.evidence
    }
    assert "runtime_evidence_update" not in json.dumps(client.create_calls[1]["input"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "artifact",
    [
        '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="read_data">',  # noqa: RUF001
        'I will check.\n<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="read_data">',  # noqa: RUF001
    ],
)
async def test_recorded_dsml_variants_are_never_published_as_final_answers(artifact):
    from tests.test_model_tool_loop import _FakeResponsesClient, _tool_snapshot
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
    )
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(artifact),
                ResponseCompleted(response_id="leak", usage={}),
            ],
            [
                *assistant_message_events("A supported answer."),
                ResponseCompleted(response_id="clean", usage={}),
            ],
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({})
        ).run(
            model="deepseek-v4-flash-vision-exp",
            input=[{"role": "user", "content": "Answer"}],
            metadata={"provider": "deepseek"},
        )
    ]
    assert len(client.create_calls) == 2
    assert (
        "".join(event.text for event in events if isinstance(event, RuntimeTextDelta))
        == "A supported answer."
    )
