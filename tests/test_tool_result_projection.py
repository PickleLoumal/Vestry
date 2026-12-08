from __future__ import annotations

import json
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    construction_only_proposal_service,
)
from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec
from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
from vestry.orchestrator.tool_result_store import (
    FileToolResultStore,
    prepare_tool_result,
)
from vestry.orchestrator.tools.registry import create_tool_registry


def _materialize_model_evidence(
    *, tool_name: str, output: dict, call_id: str = "call-1"
) -> dict:
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.tool_evidence import MaterializedToolEvidence

    run = AttributionRun.open(run_id="run-1", session_id="session-1")
    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in output["evidence"]
    )
    handles = run.ingest_tool_result(
        call_id=call_id,
        tool_name=tool_name,
        drafts=drafts,
    )
    snapshot = run.freeze()
    items = {item.evidence_id: item for item in snapshot.evidence}
    refs = {
        handle.evidence_id: f"v{position}"
        for position, handle in enumerate(snapshot.handles, start=1)
    }
    materialized = dict(output)
    materialized["evidence"] = [
        {
            **MaterializedToolEvidence(
                model_ref=refs[handle.evidence_id],
                locator=items[handle.evidence_id].locator,
                handle=handle,
                item=items[handle.evidence_id],
            ).model_dump(mode="json"),
        }
        for handle in handles
    ]
    return materialized


def _tool_def(results: ToolResultSpec) -> ToolDef:
    return ToolDef(name="t", input_schema=None, handler=None, results=results)


class _FakeQuant:
    pass


def test_prepare_tool_result_full_is_identity() -> None:
    output = {
        "report": {"metrics": {"net_worth": {"net_worth": 163850.0}}},
        "summary": "x",
        "evidence": [],
    }
    prepared = prepare_tool_result(
        call_id="c1",
        tool_name="test_financial",
        output=output,
        tool_def=_tool_def(ToolResultSpec()),
        tool_result_store=None,
        tool_runtime_state=None,
        session_id="s",
        summary="x",
    )
    assert prepared.model_output == output
    assert prepared.event_output == output


def test_prepare_tool_result_full_is_identity_market_quote_history() -> None:
    output = {
        "market_data": {"TSLA": {"price": 361.83, "currency": "USD"}},
        "summary": "snap",
        "evidence": [],
    }
    prepared = prepare_tool_result(
        call_id="c2",
        tool_name="market_quote_history",
        output=output,
        tool_def=_tool_def(ToolResultSpec()),
        tool_result_store=None,
        tool_runtime_state=None,
        session_id="s",
        summary="snap",
    )
    assert prepared.model_output == output
    assert prepared.event_output == output


def test_project_model_output_evidence_only_drops_bare_numbers() -> None:
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.runtime.json_types import freeze_json_value, thaw_json_value

    output = {
        "tool_name": "test_financial",
        "summary_text": "Liquidity coverage is healthy.",
        "availability": "available",
        "claim_constraints": ["This result is one point-in-time balance observation."],
        "query_scope": {
            "as_of": "2026-08-31",
            "reporting_currency": "HKD",
            "arguments": {"min_amount": 100, "max_amount": 5000},
        },
        "report": {
            "metrics": {
                "net_worth": {
                    "financial_structure": {"liquid_assets": 163850.0},
                },
            },
        },
        "evidence": [
            {
                "model_ref": "v1",
                "handle": {"alias": "e_aaaaaaaaaaaaaaaaaaaa"},
                "item": {
                    "evidence_id": "ev_run_aaaaaaaaaaaaaaaaaaaa",
                    "label": "Liquid Assets",
                    "display_value": "HKD 163,850",
                    "quantity": {
                        "decimal_value": "163850",
                        "dimension": "currency",
                        "canonical_unit": "HKD",
                        "currency": "HKD",
                        "measure": "liquid_assets",
                        "entity_scope": "Household",
                        "temporal_scope": "2026-07",
                        "aggregation": "closing",
                        "scenario_id": "actual",
                    },
                },
            }
        ],
    }

    result = project_model_output(output, "evidence_only")

    assert set(result.keys()) == {
        "tool_name",
        "summary_text",
        "availability",
        "claim_constraints",
        "query_scope",
        "evidence",
    }
    assert "report" not in result
    assert result["evidence"] == [
        {
            "ref": "v1",
            "answer_token": "[HKD 163,850](value:v1)",
            "dimension": "currency",
            "unit": "HKD",
            "label": "Liquid Assets",
            "kind": None,
            "field": None,
            "temporal_scope": "2026-07",
            "entity_scope": "Household",
            "measure": "liquid_assets",
            "aggregation": "closing",
            "scenario_id": "actual",
        }
    ]
    assert result["availability"] == "available"
    assert result["claim_constraints"] == [
        "This result is one point-in-time balance observation."
    ]
    assert "evidence_id" not in json.dumps(result)
    assert "decimal_value" not in json.dumps(result)
    assert "formula_value" not in json.dumps(result)
    assert thaw_json_value(freeze_json_value(result)) == result


def test_evidence_catalog_preserves_matcher_scope_facets() -> None:
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.execution import _format_evidence_catalog

    run = AttributionRun.open(
        run_id="run-projection-facets",
        session_id="session-projection-facets",
    )
    handle = run.ingest_tool_result(
        call_id="call-projection-facets",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Forecast gross inflow",
                display_value="GBP 2,046.58",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("2046.58"),
                    dimension="currency",
                    canonical_unit="GBP",
                    currency="GBP",
                    measure="gross_inflow",
                    entity_scope="Fable Harbor",
                    temporal_scope="2032-07",
                    aggregation="monthly",
                    scenario_id="forecast",
                ),
                source_revision="quant-v1",
                locator="inflow.gross",
            ),
        ),
    )[0]

    catalog = _format_evidence_catalog(run.freeze())

    assert "v1" in catalog
    assert handle.alias not in catalog
    assert "field=inflow.gross" in catalog
    assert "time=2032-07" in catalog
    assert "entity=Fable Harbor" in catalog
    assert "measure=gross_inflow" in catalog
    assert "aggregation=monthly" in catalog
    assert "scenario=forecast" in catalog
    assert 'ref=v1; answer_token="[GBP 2,046.58](value:v1)"' in catalog
    assert "GBP 2,046.58" in catalog


def test_evidence_working_set_does_not_project_unrelated_historical_evidence() -> None:
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.evidence_catalog import (
        project_evidence_catalog,
        select_initial_evidence_ids,
    )

    previous = AttributionRun.open(run_id="run-previous", session_id="session-a")
    previous.ingest_tool_result(
        call_id="call-previous",
        tool_name="ledger",
        drafts=tuple(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=f"Previous evidence {index}",
                display_value=f"HKD {index}.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(index),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="previous-v1",
                locator=f"previous.{index}",
            )
            for index in range(1, 101)
        ),
    )
    current = AttributionRun.open(run_id="run-current", session_id="session-a")
    previous_snapshot = previous.freeze()
    current.import_snapshot(
        previous_snapshot,
        evidence_ids=tuple(item.evidence_id for item in previous_snapshot.evidence),
    )
    current.ingest_tool_result(
        call_id="call-current",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Current-run evidence",
                display_value="HKD 999.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("999"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="current-v1",
                locator="current.total",
            ),
        ),
    )
    snapshot = current.freeze()

    selected_ids = select_initial_evidence_ids(snapshot)
    projection = project_evidence_catalog(snapshot, evidence_ids=selected_ids)
    catalog = projection.text

    assert len(snapshot.evidence) == 101
    assert "Current-run evidence" in catalog
    assert "Previous evidence 1" not in catalog
    assert "Previous evidence 100" not in catalog
    assert projection.evidence_ids == selected_ids
    assert len(current.freeze().evidence) == 101


def test_evidence_delta_selects_only_refs_visible_in_provider_input() -> None:
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.evidence_catalog import (
        evidence_ids_referenced_by_provider_input,
    )

    run = AttributionRun.open(run_id="run-visible", session_id="session-visible")
    run.ingest_tool_result(
        call_id="call-visible",
        tool_name="ledger",
        drafts=tuple(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=f"Merchant {index}",
                display_value=f"HKD {index}.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(index),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="revision-1",
                locator=f"merchants.{index}",
            )
            for index in (1, 2)
        ),
    )
    snapshot = run.freeze()

    selected = evidence_ids_referenced_by_provider_input(
        snapshot,
        [
            {
                "type": "function_call_output",
                "call_id": "call-visible",
                "output": '{"ref":"v2"}',
            }
        ],
    )

    assert selected == frozenset({snapshot.evidence[1].evidence_id})


def test_project_model_output_interaction_ref_keeps_typed_block_not_rich_card() -> None:
    from vestry.orchestrator.tool_result_store import project_model_output

    output = {
        "summary": "Prepared transaction proposal",
        "proposal_group": {"group_id": "pg-1", "items": [{"large": "payload"}]},
        "answer_part": {"type": "proposal_ref", "group_id": "pg-1"},
        "answer_token": "[proposal:pg-1]",
        "render_contract": "Place the token exactly once.",
    }

    assert project_model_output(output, "interaction_ref") == {
        "summary": "Prepared transaction proposal",
        "proposal_state": {"group_id": "pg-1"},
    }


# ---------------------------------------------------------------------------
# B2. Persist path must not leak bare numbers when model_view="evidence_only"
# ---------------------------------------------------------------------------


def test_prepare_tool_result_persist_evidence_only_no_bare_number_leak(
    tmp_path,
) -> None:
    store = FileToolResultStore(base_dir=tmp_path)
    output = {
        "tool_name": "test_financial",
        "summary_text": "Liquidity coverage is healthy.",
        "report": {
            "metrics": {
                "net_worth": {
                    "financial_structure": {"liquid_assets": 163850.0},
                },
            },
        },
        "evidence": [
            {
                "model_ref": "v1",
                "handle": {"alias": "e_aaaaaaaaaaaaaaaaaaaa"},
                "item": {
                    "evidence_id": "ev_run_aaaaaaaaaaaaaaaaaaaa",
                    "label": "Liquid Assets",
                    "display_value": "HKD 163,850",
                    "quantity": {
                        "decimal_value": "163850",
                        "dimension": "currency",
                        "canonical_unit": "HKD",
                    },
                },
            }
        ],
    }
    prepared = prepare_tool_result(
        call_id="c_persist",
        tool_name="test_financial",
        output=output,
        tool_def=_tool_def(
            ToolResultSpec(model_view="evidence_only", persist_above_chars=10)
        ),
        tool_result_store=store,
        tool_runtime_state=None,
        session_id="s",
        current_turn_chars=0,
        summary="x",
    )

    assert prepared.reference is not None
    assert prepared.event_output == output
    assert "report" not in prepared.model_output
    assert "evidence" not in prepared.model_output
    assert "163850" not in json.dumps(prepared.reference.to_payload(), default=str)
    fetched = store.fetch(
        session_id="s",
        reference_id=prepared.reference.reference_id,
        view="full",
    )["value"]
    assert fetched["evidence"][0]["ref"] == "v1"
    assert fetched["evidence"][0]["ref"] == "v1"
    assert "display_value" not in fetched["evidence"][0]
    assert "evidence_id" not in json.dumps(fetched)
    assert "report" not in fetched


def test_prepare_tool_result_replay_keeps_the_compact_model_view() -> None:
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

    state = ToolRuntimeState()
    output = {
        "tool_name": "budget_get_plan",
        "summary_text": "Budget plan retrieved.",
        "plan": {"total_amount": 20_000},
        "evidence": [],
    }
    tool_def = _tool_def(ToolResultSpec(model_view="evidence_only", never_persist=True))
    first = prepare_tool_result(
        call_id="call-replayed",
        tool_name="budget_get_plan",
        output=output,
        tool_def=tool_def,
        tool_result_store=None,
        tool_runtime_state=state,
        session_id="session-1",
        summary="Budget plan",
    )
    replayed = prepare_tool_result(
        call_id="call-replayed",
        tool_name="budget_get_plan",
        output=output,
        tool_def=tool_def,
        tool_result_store=None,
        tool_runtime_state=state,
        session_id="session-1",
        summary="Budget plan",
    )

    assert first.model_output == replayed.model_output
    assert "plan" not in replayed.model_output


def test_financial_runtime_tools_do_not_persist_results() -> None:
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    tool_defs = {tool_def.name: tool_def for tool_def in registry.tool_defs}

    assert {"vql_query", "vql_write", "vql_propose"} <= tool_defs.keys()
    for name in ("analysis_exec", "analysis_write"):
        assert tool_defs[name].results.never_persist is True
        assert tool_defs[name].results.model_projector is not None
        # The execution service constructs AnalysisExecutionResult. Projection
        # consumes that typed result without another whole-payload validation.
        assert tool_defs[name].results.validate_output is None


def test_custom_model_projector_preserves_typed_tool_failure_envelope() -> None:
    from vestry.orchestrator.tool_result_store import project_tool_model_output

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    tool_def = next(item for item in registry.tool_defs if item.name == "analysis_exec")
    failure = {
        "error": True,
        "error_type": "TypeError",
        "error_message": "Transaction projection is unavailable.",
        "summary": (
            "Tool 'vql' failed: TypeError: Transaction projection is unavailable."
        ),
    }

    projected = project_tool_model_output(failure, tool_def)

    assert projected == {
        "status": "failed",
        "error": True,
        "summary_text": failure["summary"],
        "availability": "unavailable",
        "error_type": "TypeError",
    }


_MARKET_EVIDENCE_ONLY_TOOL_NAMES = (
    "market_quote_history",
    "market_fx_rates",
    "market_macro_indicators",
)


def test_market_summary_text_contract_is_number_free() -> None:
    from vestry.attribution.quantity_parser import parse_visible_quantities
    from vestry.orchestrator.tools.handlers.market import (
        _MARKET_SUMMARY_TEXT,
        _UNAVAILABLE_SUMMARY_TEXT,
    )

    for name in _MARKET_EVIDENCE_ONLY_TOOL_NAMES:
        for text in (_MARKET_SUMMARY_TEXT[name], _UNAVAILABLE_SUMMARY_TEXT[name]):
            assert text.strip(), name
            assert parse_visible_quantities(text) == (), (
                f"{name}: not number-free -> {text!r}"
            )


def test_market_tools_opt_into_evidence_only() -> None:
    reg = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    defs_by_name = {td.name: td for td in reg.tool_defs}

    for name in _MARKET_EVIDENCE_ONLY_TOOL_NAMES:
        tool_def = defs_by_name.get(name)
        assert tool_def is not None, f"missing tool def: {name}"
        assert tool_def.results.model_view == "evidence_only", name


def _market_payloads() -> dict[str, dict]:
    return {
        "market_quote_history": {
            "period": "3mo",
            "market_data": {
                "BTC-USD": {
                    "price": 67_500.0,
                    "currency": "USD",
                    "change_percent": 1.2,
                }
            },
            "history_summary": {
                "BTC-USD": {
                    "period": "3mo",
                    "start_price": 60_000.0,
                    "end_price": 67_500.0,
                    "period_return_percent": 12.5,
                    "period_high": 70_000.0,
                    "period_low": 58_000.0,
                    "max_drawdown_percent": -8.2,
                    "observation_count": 63,
                    "currency": "USD",
                }
            },
        },
        "market_fx_rates": {
            "base_currency": "HKD",
            "quote_currency": "USD",
            "rate": 0.128,
            "rate_as_of": "2026-08-14",
            "retrieved_at": "2026-08-14T09:30:00+00:00",
            "source_issues": [],
        },
        "market_macro_indicators": {
            "observations": [
                {
                    "metric_id": "inflation_rate",
                    "value_ratio": 0.025,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-07-01",
                    "provider": "openbb",
                    "source_key": "cpi_yoy_us",
                }
            ],
            "source": "openbb",
            "retrieved_at": "2026-08-14T09:30:00+00:00",
            "source_issues": [],
        },
    }


@pytest.mark.parametrize("tool_name", _MARKET_EVIDENCE_ONLY_TOOL_NAMES)
def test_market_evidence_only_has_no_bare_numbers_outside_facts(tool_name: str) -> None:
    from tests.support.tool_evidence import materialize_configured_evidence
    from vestry.attribution.quantity_parser import parse_visible_quantities
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.orchestrator.tools.handlers.market import _MARKET_SUMMARY_TEXT

    payload = _market_payloads()[tool_name]
    enriched = _materialize_model_evidence(
        tool_name=tool_name,
        output=materialize_configured_evidence(tool_name, payload),
    )
    # Mirror the handler: attach a number-free qualitative summary_text.
    enriched["summary_text"] = _MARKET_SUMMARY_TEXT[tool_name]

    projected = project_model_output(enriched, "evidence_only")
    assert set(projected.keys()) <= {
        "tool_name",
        "summary_text",
        "evidence",
        "retrieved_at",
        "source_issues",
    }

    # Retrieval metadata is not an unbound financial quantity. In particular,
    # timezone offsets must not be interpreted as currency amounts.
    for key in ("retrieved_at", "source_issues"):
        if key in payload:
            assert projected[key] == payload[key]
    non_fact_blob = {
        k: v
        for k, v in projected.items()
        if k not in {"evidence", "retrieved_at", "source_issues"}
    }
    assert parse_visible_quantities(json.dumps(non_fact_blob, default=str)) == (), (
        f"{tool_name}: bare numbers leaked outside evidence -> {non_fact_blob!r}"
    )


def test_payment_proposal_amounts_are_revision_scoped_and_model_visible():
    from tests.support.tool_evidence import materialize_configured_evidence
    from vestry.orchestrator.tool_result_store import project_model_output

    payload = {
        "proposal_group": {
            "group_id": "pg-1",
            "items": [
                {
                    "item_id": "item-1",
                    "action_type": "pay_credit_card_statement",
                    "status": "pending",
                    "current_revision": {
                        "revision_id": "rev-2",
                        "impact_snapshot": {
                            "payment_amount": "100.00",
                            "payment_currency": "CNY",
                            "funding_amount": "117.00",
                            "funding_currency": "HKD",
                        },
                        "details": {
                            "statement_id": "statement-1",
                            "card_account_id": "card-1",
                            "card_account": "Pluse CNY",
                            "closing_date": "2026-10-06",
                            "payment_date": "2026-10-10",
                            "payment_kind": "statement_payment",
                        },
                        "payload": {"funding_amount": None},
                    },
                }
            ],
        },
        "answer_token": "[proposal:pg-1]",
    }
    attached = materialize_configured_evidence("vql_propose", payload)
    output = _materialize_model_evidence(tool_name="vql_propose", output=attached)
    items = [entry["item"] for entry in output["evidence"]]
    assert len(items) == 2
    assert {item["quantity"]["currency"] for item in items} == {"CNY", "HKD"}
    assert {item["quantity"]["decimal_value"] for item in items} == {"100.00", "117.00"}
    for item in items:
        assert item["quantity"]["entity_scope"] == "proposal:pg-1:item-1:rev-2"
        assert item["metadata"]["proposal_status"] == "pending"
        assert item["locator"].startswith(
            "proposal_group.items.0.current_revision.impact_snapshot."
        )
        assert item["quantity"]["measure"].startswith("proposed_")
    projected = project_model_output(output, "interaction_ref")
    assert "proposal_group" not in projected
    assert "answer_token" not in projected
    assert len(projected["evidence"]) == 2
    assert {entry["ref"] for entry in projected["evidence"]} == {"v1", "v2"}
    for cell in projected["evidence"]:
        assert cell["statement_id"] == "statement-1"
        assert cell["closing_date"] == "2026-10-06"
        assert cell["proposal_revision_id"] == "rev-2"
        assert cell["proposal_status"] == "pending"
        assert "2026-10-06" in cell["label"]


def test_pending_card_returns_next_user_action_even_when_part_of_a_batch_committed():
    from vestry.orchestrator.tool_result_store import project_model_output

    group = {"group_id": "test", "status": "pending", "items": [
        {"status": "approved"}, {"status": "pending"}
    ]}
    state = project_model_output({"proposal_group": group}, "interaction_ref")["proposal_state"]
    assert state["next_action"] == "await_card_approval"
    assert state["item_statuses"] == ["approved", "pending"]
    assert "next_action" not in project_model_output(
        {"proposal_group": {"status": "approved"}}, "interaction_ref"
    )["proposal_state"]
