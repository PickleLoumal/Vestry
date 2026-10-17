from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
    construction_only_proposal_service,
)
from vestry.attribution.anchors import value_anchor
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


# ---------------------------------------------------------------------------
# A. Characterization golden — MUST PASS NOW (default `full` = byte-identical)
# ---------------------------------------------------------------------------


def test_prepare_tool_result_full_is_identity_deep_scan() -> None:
    output = {
        "report": {"metrics": {"net_worth": {"net_worth": 163850.0}}},
        "summary": "x",
        "evidence": [],
    }
    prepared = prepare_tool_result(
        call_id="c1",
        tool_name="quant_deep_scan",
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


# ---------------------------------------------------------------------------
# B. RED 0.3a — projection evidence_only (function does not exist yet)
# ---------------------------------------------------------------------------


def test_project_model_output_evidence_only_drops_bare_numbers() -> None:
    # Local import so the rest of the module still collects while the
    # production function is intentionally absent in Phase 0.
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.runtime.json_types import freeze_json_value, thaw_json_value

    output = {
        "tool_name": "quant_deep_scan",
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
            "value_marker": "[HKD 163,850](value:v1)",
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
    assert "[GBP 2,046.58](value:v1)" in catalog
    assert "GBP 2,046.58" in catalog


def test_saved_nested_analysis_projection_cleans_only_owned_numeric_copies():
    from vestry.orchestrator.tool_result_store import project_model_output

    exact = "5757.906280050194333333333333"
    marker = "[5,757.91 HKD/month](value:v2)"
    output = {
        "result": {
            "values": [
                {
                    "evidence_ref": "v2",
                    "value_marker": marker,
                    "formula_value": exact,
                    "value": exact,
                    "currency": "HKD",
                    "per_unit": "month",
                    "temporal_scope": "2026-07",
                    "calculation": {
                        "expression": "x0 - x1",
                        "inputs": [{"evidence_ref": "v1"}],
                        "operands": [
                            {
                                "evidence_ref": "v1",
                                "field": "monthly_income",
                                "decimal_value": "33038.000000",
                                "canonical_unit": "HKD",
                                "per_unit": "month",
                                "temporal_scope": "2026-07",
                            }
                        ],
                    },
                }
            ],
        },
        "business": [
            {"value": "keep", "formula_value": "business-formula"},
            {"ref": "invoice-2", "value_marker": "literal", "value": "keep"},
            {"ref": "v3", "value": "not an authoring cell"},
            {"calculation": {"operands": [{"decimal_value": "1.2345"}]}},
        ],
    }
    saved = json.dumps(output, sort_keys=True)

    retained = json.loads(saved)
    projected = project_model_output(retained, "full")
    restored = project_model_output(json.loads(json.dumps(projected)), "full")

    assert restored == projected
    cell = restored["result"]["values"][0]
    assert cell["evidence_ref"] == "v2"
    assert cell["value_marker"] == marker
    assert cell["currency"] == "HKD"
    assert cell["per_unit"] == "month"
    assert cell["temporal_scope"] == "2026-07"
    assert "value" not in cell
    assert "formula_value" not in cell
    assert "calculation" not in cell
    assert restored["business"] == output["business"]
    assert json.dumps(retained, sort_keys=True) == saved
    assert json.dumps(output, sort_keys=True) == saved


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
                "output": '{"value_marker":"[value:v2]"}',
            }
        ],
    )

    assert selected == frozenset({snapshot.evidence[1].evidence_id})


def test_project_model_output_interaction_ref_keeps_anchor_not_rich_card() -> None:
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
        "answer_part": {"type": "proposal_ref", "group_id": "pg-1"},
        "answer_token": "[proposal:pg-1]",
        "render_contract": "Place the token exactly once.",
    }


# ---------------------------------------------------------------------------
# B2. Persist path must not leak bare numbers when model_view="evidence_only"
# ---------------------------------------------------------------------------


def test_prepare_tool_result_persist_evidence_only_no_bare_number_leak(
    tmp_path,
) -> None:
    store = FileToolResultStore(base_dir=tmp_path)
    output = {
        "tool_name": "quant_deep_scan",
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
        tool_name="quant_deep_scan",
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
    assert fetched["evidence"][0]["value_marker"] == "[HKD 163,850](value:v1)"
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
            quant_agent=_FakeQuant(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    tool_defs = {tool_def.name: tool_def for tool_def in registry.tool_defs}

    for name in (
        "quant_deep_scan",
        "quant_get_balance",
        "quant_get_cashflow",
        "budget_history_read",
    ):
        assert tool_defs[name].results.never_persist is True


# ---------------------------------------------------------------------------
# C. deep_scan keeps composite metrics distinct from point-in-time balance facts
# ---------------------------------------------------------------------------


def test_deep_scan_keeps_composite_metrics_and_source_balance_facts() -> None:
    from vestry.orchestrator.tools.evidence import _attach_evidence

    payload = {
        "report": {
            "metrics": {
                "net_worth": {
                    "net_worth": 163850.0,
                    "total_assets": 170000.0,
                    "total_liabilities": 6150.0,
                    "reporting_currency": "HKD",
                    "financial_structure": {
                        "liquid_assets": 163850.0,
                        "liquidity_coverage": {
                            "state": "available",
                            "months": 2.9,
                        },
                    },
                },
                "survival_runway": {
                    "months": 4.0,
                    "monthly_net_burn": 2_000.0,
                    "state": "finite",
                },
            },
            "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
        },
    }

    enriched = _attach_evidence("quant_deep_scan", payload)

    labels = {item.get("label") for item in enriched.get("evidence", [])}
    assert "Zero-Income Emergency Coverage (3-mo)" in labels
    assert "Net-Burn Runway (3-mo)" in labels
    assert {
        "Liquid Assets (Ledger Classification)",
        "Net Worth",
        "Total Assets",
        "Total Liabilities",
    } <= labels
    balance = [
        e
        for e in enriched["evidence"]
        if e["label"] == "Liquid Assets (Ledger Classification)"
    ]
    assert len(balance) == 1
    assert balance[0]["locator"] == (
        "report.metrics.net_worth.financial_structure.liquid_assets"
    )


# ---------------------------------------------------------------------------
# E. Task 2.5 — quant tools opt into evidence_only model view (Bug 2 end-to-end)
# ---------------------------------------------------------------------------


_EVIDENCE_ONLY_TOOL_NAMES = (
    "quant_deep_scan",
    "quant_get_balance",
    "quant_get_expenses",
    "quant_get_income",
    "quant_get_cashflow",
    "budget_history_read",
    "quant_account_snapshot",
    "goal_portfolio_read",
    "goal_definition_read",
    "goal_health_series_read",
)


def test_quant_tools_opt_into_evidence_only() -> None:
    from types import SimpleNamespace

    reg = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    defs_by_name = {td.name: td for td in reg.tool_defs}

    for name in _EVIDENCE_ONLY_TOOL_NAMES:
        tool_def = defs_by_name.get(name)
        assert tool_def is not None, f"missing tool def: {name}"
        assert tool_def.results.model_view == "evidence_only", name
        assert tool_def.results.output_schema is not None, name
        assert tool_def.results.validate_output is not None, name
        assert tool_def.results.materialized_output_schema is not None, name
        assert tool_def.results.validate_materialized_output is not None, name


def test_custom_model_projector_preserves_typed_tool_failure_envelope() -> None:
    from types import SimpleNamespace

    from vestry.orchestrator.tool_result_store import project_tool_model_output

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    tool_def = next(
        item for item in registry.tool_defs if item.name == "ledger_transactions_query"
    )
    failure = {
        "error": True,
        "error_type": "TypeError",
        "error_message": "Transaction projection is unavailable.",
        "summary": (
            "Tool 'ledger_transactions_query' failed: TypeError: "
            "Transaction projection is unavailable."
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


def test_budget_plan_uses_compact_evidence_model_view() -> None:
    from types import SimpleNamespace

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    tool_def = next(
        item for item in registry.tool_defs if item.name == "budget_get_plan"
    )

    assert tool_def.results.never_persist is True
    assert tool_def.results.model_view == "evidence_only"


@pytest.mark.asyncio
async def test_budget_plan_handler_preserves_meaning_through_compact_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from vestry.attribution.scope import scope_fingerprint
    from vestry.orchestrator.tools.handlers import budget as budget_handlers

    class FakeBudgetRepo:
        def __init__(self, *, market_data_provider) -> None:
            assert market_data_provider is CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER

        async def get_plan(
            self,
            *,
            month: str,
            as_of_date=None,
            assume_total=None,
        ) -> dict[str, object]:
            assert month == "2026-07"
            assert as_of_date == date(2026, 7, 22)
            assert assume_total is None
            query_scope = {
                "ledger_id": "ledger-test",
                "entity_scope": "ledger:ledger-test",
                "month": month,
                "as_of": "2026-07-22",
                "timezone": "Asia/Hong_Kong",
                "reporting_currency": "HKD",
                "category_grain": "root_expense",
                "respect_budget_exclusion": True,
            }
            return {
                "availability": "available",
                "unavailable_reason": None,
                "issues": [],
                "query_scope": query_scope,
                "scope_fingerprint": scope_fingerprint(query_scope),
                "source_revision": "revision-test",
                "ledger_id": "ledger-test",
                "timezone": "Asia/Hong_Kong",
                "month": month,
                "source_type": "template",
                "effective_month": month,
                "total_amount": 20_000.0,
                "currency": "HKD",
                "allocated_amount": 19_900.0,
                "tag_allocated_amount": 19_900.0,
                "unallocated_amount": 100.0,
                "spent": 19_047.62,
                "remaining": 952.38,
                "utilization_pct": 95.24,
                "period_start": "2026-07-01",
                "period_end": "2026-07-31",
                "as_of_date": "2026-07-22",
                "period_day_count": 31,
                "elapsed_day_count": 21,
                "remaining_day_count": 10,
                "period_daily_budget_amount": 645.16,
                "daily_budget_amount": 95.24,
                "pace": {
                    "status": "deficit",
                    "expected_amount": 13_548.39,
                    "expected_pct": 67.74,
                    "actual_pct": 95.24,
                    "delta_pct": 27.5,
                    "reserve_amount": 0.0,
                    "deficit_amount": 5_499.23,
                    "expected_basis": "planned",
                    "historical_blend_weight": 0.0,
                    "projected_month_end_amount": 28_121.49,
                    "projected_remaining_spend": 9_073.87,
                    "headroom_ratio": 0.1,
                    "eta_date": "2026-07-25",
                    "eta_status": "runs_out_before_month_end",
                    "eta_basis": "current_rate",
                    "projection_method": "current_rate",
                    "historical_risk_pct": None,
                    "historical_risk_band": None,
                    "historical_sample_count": 0,
                    "historical_expected_sample_count": 0,
                    "historical_expected_required_sample_count": 3,
                    "historical_required_sample_count": 5,
                    "historical_effective_sample_count": 0.0,
                    "historical_window_months": 6,
                    "historical_projected_p25_amount": None,
                    "historical_projected_p50_amount": None,
                    "historical_projected_p75_amount": None,
                    "historical_eta_date": None,
                    "historical_unavailable_reason": "insufficient_history",
                },
                "categories": [
                    {
                        "category_id": "cat-shopping",
                        "category_name": "Shopping",
                        "allocated_amount": 500.0,
                        "spent": 1_015.12,
                        "remaining": -515.12,
                        "utilization_pct": 203.02,
                        "allocation_pct": 2.5,
                        "period_daily_budget_amount": 16.13,
                        "daily_budget_amount": -51.51,
                        "overspend_amount": 515.12,
                        "overspend_pct": 103.02,
                    }
                ],
                "leaf_allocations": [],
                "tags": [
                    {
                        "tag": "Unexpected Expenses",
                        "allocated_amount": 1_500.0,
                        "spent": 1_255.98,
                        "remaining": 244.02,
                        "utilization_pct": 83.73,
                        "allocation_pct": 7.5,
                        "period_daily_budget_amount": 48.39,
                        "daily_budget_amount": 24.4,
                        "overspend_amount": 0.0,
                        "overspend_pct": 0.0,
                    }
                ],
            }

    monkeypatch.setattr(budget_handlers, "LedgerBudgetRepository", FakeBudgetRepo)
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    handler = registry.handlers["budget_get_plan"]
    tool_def = next(
        item for item in registry.tool_defs if item.name == "budget_get_plan"
    )

    raw_output = await handler({"month": "2026-07", "as_of": "2026-07-22"})
    assert tool_def.results.validate_output is not None
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence

    validated = tool_def.results.validate_output(raw_output)
    attached = attach_tool_evidence(
        "budget_get_plan",
        validated,
        tool_def.evidence,
    )
    assert tool_def.results.validate_materialized_output is not None
    attached = tool_def.results.validate_materialized_output(attached)
    materialized = _materialize_model_evidence(
        tool_name="budget_get_plan",
        output=attached,
    )
    prepared = prepare_tool_result(
        call_id="budget-call",
        tool_name="budget_get_plan",
        output=materialized,
        tool_def=tool_def,
        tool_result_store=None,
        tool_runtime_state=None,
        session_id="budget-session",
        summary="Budget plan",
    )

    assert prepared.model_output["summary_text"]
    assert "spent" not in raw_output
    assert "pace" not in raw_output
    assert set(raw_output["categories"][0]) == {
        "category_id",
        "category_name",
        "allocated_amount",
    }
    assert prepared.model_output["scope"]["source_revision"] == "revision-test"
    assert prepared.model_output["totals"]["budget"]["ref"].startswith("v")
    budget = prepared.model_output["totals"]["budget"]
    assert budget.get("per_unit") is None
    assert "HKD/month" not in budget["value_marker"]
    category = prepared.model_output["categories"][0]["metrics"]["budget"]
    assert category.get("per_unit") is None
    assert "planned_monthly_spending" not in prepared.model_output["totals"]
    category_name = prepared.model_output["categories"][0]["name"]
    assert category_name["value_marker"] == value_anchor(
        category_name["ref"], "Shopping"
    )
    assert prepared.model_output["categories"] == [
        {
            "category_id": "cat-shopping",
            "name": category_name,
            "metrics": {
                "budget": prepared.model_output["categories"][0]["metrics"]["budget"]
            },
        }
    ]

    execution_handler = registry.handlers["budget_analyze_execution"]
    execution_def = next(
        item for item in registry.tool_defs if item.name == "budget_analyze_execution"
    )
    execution_output = await execution_handler(
        {"month": "2026-07", "as_of": "2026-07-22"}
    )
    assert execution_def.results.validate_output is not None
    execution_validated = execution_def.results.validate_output(execution_output)
    execution_attached = attach_tool_evidence(
        "budget_analyze_execution",
        execution_validated,
        execution_def.evidence,
    )
    assert execution_def.results.validate_materialized_output is not None
    execution_attached = execution_def.results.validate_materialized_output(
        execution_attached
    )
    execution_materialized = _materialize_model_evidence(
        tool_name="budget_analyze_execution",
        output=execution_attached,
        call_id="execution-call",
    )
    execution_prepared = prepare_tool_result(
        call_id="execution-call",
        tool_name="budget_analyze_execution",
        output=execution_materialized,
        tool_def=execution_def,
        tool_result_store=None,
        tool_runtime_state=None,
        session_id="budget-session",
        summary="Budget execution",
    )
    shopping = execution_prepared.model_output["categories"][0]
    assert shopping["status"] == "unknown"  # No server health in this legacy fixture.
    assert set(shopping["metrics"]) >= {
        "budget",
        "spent",
        "remaining",
        "utilization",
        "remaining_daily_budget",
        "overspend_amount",
    }
    assert "field" not in json.dumps(execution_prepared.model_output)


def test_budget_execution_projection_groups_high_cardinality_evidence() -> None:
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.orchestrator.tools.evidence import _attach_evidence
    from vestry.orchestrator.tools.model_projection import (
        project_budget_execution_for_model,
    )

    categories = []
    for index in range(21):
        allocated = 500.0 + (index * 50)
        spent = allocated * (1.25 if index == 0 else (0.95 if index == 1 else 0.4))
        categories.append(
            {
                "category_id": f"cat-{index:02d}",
                "forecast": {
                    "pace": {
                        "health": "exhausted" if spent >= allocated else "on_track"
                    }
                },
                "category_name": f"Category {index:02d}",
                "allocated_amount": allocated,
                "spent": spent,
                "remaining": allocated - spent,
                "utilization_pct": spent / allocated * 100,
                "allocation_pct": allocated / 20_000 * 100,
                "period_daily_budget_amount": allocated / 31,
                "daily_budget_amount": (allocated - spent) / 10,
            }
        )
    tags = [
        {
            "tag": name,
            "allocated_amount": 5_000.0,
            "spent": 3_000.0,
            "remaining": 2_000.0,
            "utilization_pct": 60.0,
            "allocation_pct": 25.0,
            "period_daily_budget_amount": 161.29,
            "daily_budget_amount": 200.0,
        }
        for name in ("Fixed Expenses", "Daily Expenses", "Unexpected Expenses")
    ]
    payload = {
        "availability": "available",
        "month": "2026-07",
        "as_of_date": "2026-07-22",
        "currency": "HKD",
        "source_revision": "revision-21",
        "scope_fingerprint": "f" * 64,
        "projection_focus": {
            "category_ids": ["cat-05"],
            "category_names": [],
            "tags": [],
        },
        "total_amount": 20_000.0,
        "allocated_amount": sum(item["allocated_amount"] for item in categories),
        "tag_allocated_amount": 15_000.0,
        "spent": sum(item["spent"] for item in categories),
        "remaining": 7_000.0,
        "utilization_pct": 65.0,
        "period_day_count": 31,
        "elapsed_day_count": 21,
        "remaining_day_count": 10,
        "period_daily_budget_amount": 645.16,
        "daily_budget_amount": 700.0,
        "pace": {
            "status": "deficit",
            "expected_amount": 13_548.39,
            "expected_pct": 67.74,
            "actual_pct": 75.0,
            "delta_pct": 7.26,
            "reserve_amount": 0.0,
            "deficit_amount": 1_451.61,
            "projected_month_end_amount": 22_142.86,
            "projected_remaining_spend": 7_142.86,
            "eta_status": "runs_out_before_month_end",
            "eta_basis": "current_rate",
        },
        "categories": categories,
        "tags": tags,
    }
    attached = _attach_evidence("budget_analyze_execution", payload)
    materialized = _materialize_model_evidence(
        tool_name="budget_analyze_execution", output=attached
    )
    grouped = project_budget_execution_for_model(materialized)
    generic = project_model_output(materialized, "evidence_only")

    assert len(materialized["evidence"]) >= 170
    assert all(
        "/pace/" not in str(item.get("locator") or "")
        for item in materialized["evidence"]
    )
    assert "pace" not in grouped
    assert set(grouped["totals"]) >= {
        "budget",
        "spent",
        "remaining",
        "utilization",
        "period_days",
        "elapsed_days",
        "remaining_days",
        "planned_daily_budget",
        "remaining_daily_budget",
    }
    assert len(grouped["categories"]) == 21
    assert len(grouped["tags"]) == 3
    assert all(
        set(row["metrics"]) >= {"budget", "spent", "remaining", "utilization"}
        for row in grouped["categories"]
    )
    assert grouped["categories"][0]["status"] == "exhausted"
    assert "remaining_daily_budget" in grouped["categories"][0]["metrics"]
    assert "requested_focus" in grouped["categories"][5]["attention_reasons"]
    assert "remaining_daily_budget" in grouped["categories"][5]["metrics"]
    assert "remaining_daily_budget" not in grouped["categories"][6]["metrics"]
    projected_text = json.dumps(grouped)
    assert len(projected_text) < len(json.dumps(generic)) * 0.55
    assert all(
        field not in projected_text
        for field in (
            "projected_month_end_amount",
            "historical_risk_pct",
            "historical_risk_band",
            "historical_projected_p25_amount",
            "historical_projected_p50_amount",
            "historical_projected_p75_amount",
            "historical_eta_date",
            "eta_date",
        )
    )
    assert "locator" not in projected_text
    assert "field" not in projected_text


def test_deep_scan_model_view_has_no_bare_composite_metrics() -> None:
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.orchestrator.tools.evidence import _attach_evidence

    payload = {
        "report": {
            "metrics": {
                "net_worth": {
                    "net_worth": 163850.0,
                    "total_assets": 170000.0,
                    "total_liabilities": 6150.0,
                    "reporting_currency": "HKD",
                    "financial_structure": {
                        "liquid_assets": 163850.0,
                        "liquidity_coverage": {
                            "state": "available",
                            "months": 2.9,
                        },
                    },
                },
                "survival_runway": {
                    "months": 4.0,
                    "monthly_net_burn": 2_000.0,
                    "state": "finite",
                },
            },
            "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
        },
    }

    enriched = _materialize_model_evidence(
        tool_name="quant_deep_scan",
        output=_attach_evidence("quant_deep_scan", payload),
    )
    enriched["summary_text"] = "Full financial health scan completed from ledger data."
    projected = project_model_output(enriched, "evidence_only")

    # The raw `report` blob (the source of the bare-number leak in Bug 2) is gone.
    assert "report" not in projected
    assert set(projected.keys()) <= {"tool_name", "summary_text", "evidence"}
    # No raw report number survives OUTSIDE the cited evidence list. Evidence
    # legitimately carries the quantities used by Guardian/critic.
    non_fact_blob = {k: v for k, v in projected.items() if k != "evidence"}
    assert "2.9" not in json.dumps(non_fact_blob, default=str)
    assert any(
        item.get("label") == "Zero-Income Emergency Coverage (3-mo)"
        for item in projected.get("evidence", [])
    )


# ---------------------------------------------------------------------------
# F. Phase 3.2 / 3.3 — market tools opt into evidence_only and expose
# zero bare numbers OUTSIDE evidence[].
# ---------------------------------------------------------------------------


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
    from types import SimpleNamespace

    reg = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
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
    from vestry.attribution.quantity_parser import parse_visible_quantities
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.orchestrator.tools.evidence import _attach_evidence
    from vestry.orchestrator.tools.handlers.market import _MARKET_SUMMARY_TEXT

    payload = _market_payloads()[tool_name]
    enriched = _materialize_model_evidence(
        tool_name=tool_name,
        output=_attach_evidence(tool_name, payload),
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


def test_merchant_spending_projection_uses_canonical_aggregates_and_value_refs() -> (
    None
):
    from vestry.attribution.scope import scope_payload_with_fingerprint
    from vestry.orchestrator.tools.evidence import _attach_evidence
    from vestry.orchestrator.tools.model_projection import (
        project_merchant_spending_summary_for_model,
    )

    identity = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "tool_name": "ledger_merchant_spending_summary",
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "start_date": "2026-04-01",
        "end_date": "2026-06-10",
        "transaction_types": ["expense"],
        "account_ids": [],
        "category_ids": [],
        "currencies": ["HKD"],
    }
    scope = scope_payload_with_fingerprint(
        {
            **identity,
            "cursor_after_currency": None,
            "cursor_after_rank": None,
            "cursor_after_merchant_key": None,
            "limit": 50,
            "query_fingerprint": scope_payload_with_fingerprint(identity)[
                "scope_fingerprint"
            ],
        }
    )
    merchant = {
        "rank": 1,
        "merchant_key": "starbucks central",
        "merchant": "Starbucks Central",
        "currency": "HKD",
        "total_amount": "120.00",
        "transaction_count": 2,
        "average_amount": "60.00",
        "minimum_amount": "60.00",
        "maximum_amount": "60.00",
        "first_transaction_date": "2026-05-10",
        "last_transaction_date": "2026-06-01",
        "is_repeated": True,
    }
    second_merchant = {
        **merchant,
        "rank": 2,
        "merchant_key": "corner tea",
        "merchant": "Corner Tea",
        "total_amount": "18.00",
        "average_amount": "9.00",
        "minimum_amount": "9.00",
        "maximum_amount": "9.00",
    }
    attached = _attach_evidence(
        "ledger_merchant_spending_summary",
        {
            "availability": "available",
            "summary_text": "Merchant spending aggregation completed.",
            "query_scope": scope,
            "scope_fingerprint": scope["scope_fingerprint"],
            "source_revision": "revision-1",
            "matched_transaction_count": 4,
            "merchant_count": 2,
            "returned_merchant_count": 2,
            "next_cursor": "cursor-next",
            "has_more": True,
            "excluded_unidentified_count": 0,
            "currency_totals": [{"currency": "HKD", "amount": "138.00", "count": 4}],
            "merchants": [merchant, second_merchant],
        },
    )
    materialized = _materialize_model_evidence(
        tool_name="ledger_merchant_spending_summary",
        output=attached,
    )
    source_values = {
        entry["model_ref"]: entry["item"]["display_value"]
        for entry in materialized["evidence"]
    }
    projected = project_merchant_spending_summary_for_model(materialized)

    item = projected["merchants"][0]
    for cell in (
        item["merchant"],
        item["is_repeated"],
        item["rank"],
        item["total_amount"],
        item["transaction_count"],
        projected["merchant_count"],
        projected["returned_merchant_count"],
        projected["excluded_unidentified_count"],
    ):
        assert cell["value_marker"] == value_anchor(
            cell["ref"], source_values[cell["ref"]]
        )
        assert "display_value" not in cell
        assert "formula_value" not in cell
        assert "decimal_value" not in cell
    for cell in (item["first_transaction_date"], item["last_transaction_date"]):
        assert cell["value_marker"] == value_anchor(
            cell["ref"], source_values[cell["ref"]]
        )
        assert cell["citation_marker"] == f"[cite:{cell['ref']}]"
    assert projected["currency_totals"][0]["amount"]["value_marker"] == value_anchor(
        projected["currency_totals"][0]["amount"]["ref"],
        source_values[projected["currency_totals"][0]["amount"]["ref"]],
    )
    assert projected["next_cursor"] == "cursor-next"
    second = projected["merchants"][1]
    assert second["merchant_key"] == "corner tea"
    for cell in (second["rank"], second["total_amount"]):
        assert cell["value_marker"] == value_anchor(
            cell["ref"], source_values[cell["ref"]]
        )
        assert "display_value" not in cell


def test_payment_proposal_amounts_are_revision_scoped_and_model_visible():
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.orchestrator.tools.evidence import _attach_evidence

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
    attached = _attach_evidence("propose_credit_card_payment", payload)
    output = _materialize_model_evidence(
        tool_name="propose_credit_card_payment", output=attached
    )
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
    assert projected["answer_token"] == "[proposal:pg-1]"
    assert len(projected["evidence"]) == 2
    assert {entry["ref"] for entry in projected["evidence"]} == {"v1", "v2"}
    for cell in projected["evidence"]:
        assert cell["statement_id"] == "statement-1"
        assert cell["closing_date"] == "2026-10-06"
        assert cell["proposal_revision_id"] == "rev-2"
        assert cell["proposal_status"] == "pending"
        assert "2026-10-06" in cell["label"]


def test_account_definition_survives_tool_projection_and_history_rehydration():
    from vestry.attribution.contracts import EvidenceItem
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.orchestrator.tools.evidence import _attach_evidence
    from vestry.orchestrator.tools.model_projection import (
        project_accounts_read_for_model,
    )

    output = _materialize_model_evidence(
        tool_name="ledger_accounts_read",
        output=_attach_evidence(
            "ledger_accounts_read",
            {
                "count": 1,
                "query_scope": {"ledger_id": "ledger-1", "as_of": "2026-10-14"},
                "accounts": [
                    {
                        "id": "card-1",
                        "name": "Pluse CNY",
                        "type": "credit_card",
                        "currency_code": "CNY",
                        "current_balance": "-1981.30",
                    }
                ],
            },
        ),
    )
    entry = next(
        e
        for e in output["evidence"]
        if e["item"]["locator"].endswith(".current_balance")
    )
    projected = project_accounts_read_for_model(output)
    assert projected["query_scope"] == output["query_scope"]
    cell = projected["accounts"][0]["current_balance"]
    assert cell["ref"] == entry["model_ref"]
    assert cell["definition"] == entry["item"]["metadata"]["calculation_method"]
    assert (
        "positive is overpayment, negative is accounting liability"
        in cell["definition"]
    )
    assert cell["label"] == entry["item"]["label"]
    # Older retained authoring cells are refreshed from the canonical snapshot,
    # rather than keeping a stale interpretation alongside the new value.
    retained = {
        "ref": cell["ref"],
        "value_marker": "[stale](value:v1)",
        "definition": "stale",
    }
    restored = project_model_output(
        retained,
        "full",
        canonical_evidence={
            cell["ref"]: EvidenceItem.model_validate_json(json.dumps(entry["item"])),
        },
    )
    assert restored == cell
    assert project_model_output(restored, "full") == restored


def test_account_snapshot_keeps_scope_and_canonical_balance_reference():
    from vestry.orchestrator.tools.evidence import _attach_evidence
    from vestry.orchestrator.tools.model_projection import (
        project_account_snapshot_for_model,
    )

    output = _materialize_model_evidence(
        tool_name="quant_account_snapshot",
        output=_attach_evidence(
            "quant_account_snapshot",
            {
                "availability": "available",
                "query_scope": {"ledger_id": "ledger-1", "as_of": "2026-10-14"},
                "account": {
                    "id": "card-1",
                    "name": "Card",
                    "type": "credit_card",
                    "currency_code": "HKD",
                    "current_balance": "-100",
                },
            },
        ),
    )
    projected = project_account_snapshot_for_model(output)
    assert projected["query_scope"] == output["query_scope"]
    entry = next(
        e
        for e in output["evidence"]
        if e["item"]["locator"] == "account.current_balance"
    )
    assert projected["account"]["current_balance"]["ref"] == entry["model_ref"]
    assert projected["account"]["current_balance"]["value_marker"] == value_anchor(
        entry["model_ref"], entry["item"]["display_value"]
    )
