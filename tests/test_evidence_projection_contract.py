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


def test_category_facts_keep_distinct_identity_for_duplicate_leaf_names():
    from tests.test_tool_result_projection import _materialize_model_evidence
    from tests.test_tools_registry_golden import _build_registry
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
    from vestry.orchestrator.tool_result_store import project_tool_model_output

    tool = next(
        tool
        for tool in _build_registry().tool_defs
        if tool.name == "ledger_categories_read"
    )
    source = {
        "ledger_id": "ledger-1",
        "total": 2,
        "include_archived": False,
        "source_revision": "revision-1",
        "availability": "available",
        "items": [
            {
                "id": key,
                "name": "Other",
                "full_path": f"{parent} / Other",
                "type": "expense",
                "parent_id": parent,
                "depth": 1,
                "is_leaf": True,
                "is_budgetable": True,
                "transaction_count": 2,
                "notes": None,
                "icon_key": None,
                "color": None,
                "sort_order": 0,
                "archived_at": None,
                "created_at": None,
                "last_applied_at": None,
            }
            for key, parent in (("cat-a", "Dining"), ("cat-b", "Travel"))
        ],
    }
    source = tool.results.validate_output(source)
    attached = attach_tool_evidence(tool.name, source, tool.evidence)
    materialized = _materialize_model_evidence(tool_name=tool.name, output=attached)
    projected = project_tool_model_output(materialized, tool)
    canonical_by_ref = {
        row["model_ref"]: row["item"] for row in materialized["evidence"]
    }
    for index, item in enumerate(projected["items"]):
        assert item["id"] == source["items"][index]["id"]
        for field in ("name", "full_path", "transaction_count"):
            cell = item[field]
            evidence = canonical_by_ref[cell["ref"]]
            assert evidence["locator"] == f"items.{index}.{field}"
            assert evidence["metadata"]["authoring_record"]["record_id"] == item["id"]
            assert cell["value_marker"] == value_anchor(
                cell["ref"], evidence["display_value"]
            )
    assert projected["items"][0]["name"]["ref"] != projected["items"][1]["name"]["ref"]


def test_upcoming_occurrence_context_is_lossless_and_keeps_independent_sources():
    from copy import deepcopy

    from tests.test_tool_result_projection import _materialize_model_evidence
    from tests.test_tools_registry_golden import _build_registry
    from vestry.attribution.references import model_evidence_cell
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
    from vestry.orchestrator.tools.model_projection import (
        project_upcoming_payments_for_model,
    )

    tool = next(
        tool
        for tool in _build_registry().tool_defs
        if tool.name == "ledger_upcoming_payments_read"
    )
    # Equal amounts and labels do not identify a plan; changed source detail
    # also stays separate even when the canonical source ID is unchanged.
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
        "tool_name": tool.name,
        "obligations": obligations,
        "count": len(obligations),
        "query_scope": {"as_of": "2026-10-13", "horizon_date": "2026-12-31"},
    }
    attached = attach_tool_evidence(tool.name, source, tool.evidence)
    materialized = _materialize_model_evidence(tool_name=tool.name, output=attached)
    captured = deepcopy(materialized)
    projected = project_upcoming_payments_for_model(materialized)
    groups = projected["scheduled_debt_charges"]["obligations"]
    assert len(groups) == 3
    assert materialized == captured
    assert "_source_position" not in json.dumps(projected)
    indexed = {
        row["item"]["locator"]: model_evidence_cell(row["model_ref"], row["item"])
        for row in materialized["evidence"]
    }
    positions = {row["occurrence_key"]: i for i, row in enumerate(obligations)}
    refs = set()
    for group in groups:
        first = positions[group["occurrences"][0]["occurrence_key"]]
        assert group["name"] == indexed[f"obligations.{first}.name"]
        shared = group.get("shared_occurrence_field_attributes", {})
        for occurrence in group["occurrences"]:
            position = positions[occurrence["occurrence_key"]]
            for field, source_field in (
                ("amount", "amount"),
                ("scheduled_charge_date", "due_date"),
                ("status", "status"),
            ):
                restored = {
                    **shared.get(field, {}),
                    **occurrence[field],
                }
                assert restored == indexed[f"obligations.{position}.{source_field}"]
                assert restored["ref"] not in refs
                refs.add(restored["ref"])
    assert "shared_occurrence_field_attributes" in groups[0]
    assert "shared_occurrence_field_attributes" not in groups[1]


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
                metadata={"analysis_value_kind": "simulation"},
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
                handle=handle,
                item=by_id[handle.evidence_id],
            ).model_dump(mode="json")
            for handle in handles
        ],
    }
    return snapshot, output


def test_subscription_search_nested_schedule_and_pause_fields_keep_source_refs():
    from copy import deepcopy

    from tests.test_tool_result_projection import _materialize_model_evidence
    from vestry.orchestrator.tools.evidence import _attach_evidence
    from vestry.orchestrator.tools.model_projection import (
        project_subscriptions_for_model,
    )

    source = {
        "count": 1,
        "subscriptions": [
            {
                "id": "paused-sub",
                "name": "Membership",
                "amount": "100.00",
                "currency": "HKD",
                "active": False,
                "schedule": {"frequency": "monthly", "effective_from": "2026-08-01"},
                "pause_intervals": [{"paused_from": "2026-09-01", "resumed_on": None}],
                "tags": ["Fixed expenses"],
            }
        ],
    }
    before = deepcopy(source)
    attached = _attach_evidence("subscription_search", source)
    materialized = _materialize_model_evidence(
        tool_name="subscription_search", output=attached
    )
    row = project_subscriptions_for_model(materialized)["subscriptions"][0]
    by_ref = {item["model_ref"]: item["item"] for item in materialized["evidence"]}
    cells = {
        "schedule.frequency": row["schedule"]["frequency"],
        "schedule.effective_from": row["schedule"]["effective_from"],
        "pause_intervals.0.paused_from": row["pause_intervals"][0]["paused_from"],
        "tags.0": row["tags"][0],
    }
    assert row["frequency"] == row["schedule"]["frequency"]
    assert row["pause_intervals"][0]["resumed_on"] is None
    assert source == before
    for path, cell in cells.items():
        evidence = by_ref[cell["ref"]]
        assert evidence["locator"] == f"subscriptions.0.{path}"
        assert evidence["metadata"]["authoring_record"]["record_id"] == "paused-sub"
        assert cell["value_marker"] == value_anchor(
            cell["ref"], evidence["display_value"]
        )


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
    assert cells[0]["analysis_value_kind"] == "simulation"
    assert cells[0]["scenario_id"] == "income_interruption"
    assert cells[0]["value_marker"] == value_anchor("v1", "HKD 100.00")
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
    assert "analysis_value_kind=simulation" in catalog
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

    authored_value_1 = value_anchor("v1", "HKD 100.00")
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
