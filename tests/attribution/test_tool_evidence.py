from __future__ import annotations

import asyncio
import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.application.services.ledger_transaction_query_contract import (
    make_ledger_transaction_query_scope,
)
from vestry.attribution import AnswerAttributor
from vestry.attribution.contracts import (
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)
from vestry.attribution.run import (
    AttributionRun,
    DerivationResolutionError,
)
from vestry.attribution.scope import (
    canonical_scope_payload,
    formula_scope_payload,
    scope_fingerprint,
    scope_payload_with_fingerprint,
)
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    canonical_tool_result_payload,
    observation_to_evidence,
    observations_to_evidence,
    source_revision_for_tool_result,
    tool_result_payload_hash,
)
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolEvidenceSpec,
    ToolOutputContractError,
)
from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
from vestry.orchestrator.tool_outcome import ToolOutcome, ToolOutcomeKind
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.evidence import (
    _attach_evidence,
    _evidence_spec_for_tool,
)


def _formula_issue_codes(
    observations: list[EvidenceObservation],
    *,
    run_id: str,
) -> set[str]:
    run = AttributionRun.open(run_id=run_id, session_id=f"session-{run_id}")
    run.ingest_tool_result(
        call_id=f"call-{run_id}",
        tool_name="quant",
        drafts=observations_to_evidence(
            observations,
            source_revision=f"{run_id}-v1",
        ),
    )
    snapshot = run.freeze()
    output_ids = {formula.output_evidence_id for formula in snapshot.formulas}
    handles = [
        handle for handle in snapshot.handles if handle.evidence_id in output_ids
    ]
    answer = AnswerAttributor.compile(
        raw_markdown="; ".join(f"Result [value:{handle.alias}]" for handle in handles),
        evidence=snapshot,
    )
    return {issue.code for issue in GuardianAgent().validate(answer).issues}


def test_model_claim_constraints_do_not_change_source_proof_identity() -> None:
    payload = {
        "balance": {"net_worth": "100.00"},
        "claim_constraints": ["Point-in-time observation only."],
    }

    assert canonical_tool_result_payload(payload) == {
        "balance": {"net_worth": "100.00"}
    }


def test_extracted_currency_value_becomes_exact_typed_evidence() -> None:
    # Producer display precision is recorded separately from the exact value.
    # The canonical Decimal must never be rewritten to look like its rendering.
    draft = observation_to_evidence(
        EvidenceObservation(
            source="quant",
            kind="observation",
            label="Net Worth",
            display_value="HKD 0.30",
            numeric_value=Decimal("0.30000000000000004"),
            unit="currency",
            currency="HKD",
            locator="balance.net_worth",
            api_endpoint="ledger_sql/get_net_worth",
            scope="user_financial",
        ),
        source_revision="sha256:" + "a" * 64,
    )

    assert draft.quantity is not None
    assert draft.quantity.decimal_value == Decimal("0.30000000000000004")
    assert draft.quantity.dimension == "currency"
    assert draft.quantity.currency == "HKD"
    assert len(draft.presentations) == 1
    assert draft.presentations[0].operation == "quantize"
    assert draft.presentations[0].display_decimal == Decimal("0.30")
    assert draft.presentations[0].quantum == Decimal("0.01")
    assert draft.locator == "balance.net_worth"
    assert draft.metadata["scope"] == "user_financial"
    assert "numeric_value" not in draft.model_dump(mode="json")


def test_display_identity_gap_beyond_rounding_is_not_reconciled() -> None:
    # A wrong-scale display (ratio rendered as a percentage) is a genuine
    # extractor bug: the identity must stay untouched so Guardian fails
    # closed instead of silently adopting an unproven number.
    draft = observation_to_evidence(
        EvidenceObservation(
            source="calc",
            kind="ratio",
            label="Concentration Ratio",
            display_value="15.3%",
            numeric_value=Decimal("0.153"),
            unit="percent",
            locator="risk.concentration_ratio",
        ),
        source_revision="sha256:" + "b" * 64,
    )

    assert draft.quantity is not None
    assert draft.quantity.decimal_value == Decimal("0.153")
    assert draft.presentations == ()


def test_extracted_value_requires_a_provenance_locator() -> None:
    with pytest.raises(ValueError, match="locator"):
        EvidenceObservation(
            source="quant",
            kind="metric",
            label="Unlocated",
            display_value="1",
            numeric_value=Decimal(1),
            locator="",
        )


def test_observation_rejects_binary_float_as_quantity_identity() -> None:
    with pytest.raises(ValueError, match="numeric_value"):
        EvidenceObservation(
            source="calc",
            kind="observation",
            label="Unsafe float",
            display_value="0.1",
            numeric_value=0.1,
            locator="result.value",
        )


def test_opaque_computation_is_not_promoted_to_verified_calculation() -> None:
    draft = observation_to_evidence(
        EvidenceObservation(
            source="calc",
            kind="derived",
            label="Projected balance",
            display_value="HKD 120.00",
            numeric_value=Decimal("120.00"),
            unit="currency",
            currency="HKD",
            locator="projection.balance",
            calculation_method="Projection engine output",
        ),
        source_revision="projection-r1",
    )

    assert draft.kind == "observation"
    assert draft.metadata["calculation_method"] == "Projection engine output"
    assert "formula_id" not in draft.metadata


def test_unresolvable_derivation_is_rejected_without_partial_run_mutation() -> None:
    run = AttributionRun.open(run_id="run-derive", session_id="session-tool")
    output = EvidenceDraft(
        source="calc",
        kind="calculation",
        label="Net worth",
        display_value="HKD 80.00",
        quantity={
            "decimal_value": Decimal("80.00"),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        },
        source_revision="calc-v1",
        locator="balance.net_worth",
        derivation=EvidenceDerivationDraft(
            expression="x0 - x1",
            inputs=(
                EvidenceDerivationInput(locator="balance.assets"),
                EvidenceDerivationInput(locator="balance.liabilities"),
            ),
        ),
    )

    with pytest.raises(DerivationResolutionError, match=r"balance\.assets"):
        run.ingest_tool_result(
            call_id="call-derive",
            tool_name="quant",
            drafts=[output],
        )

    assert run.freeze().evidence == ()
    assert run.freeze().formulas == ()


def test_formula_requires_explicit_comparison_for_mixed_analysis_scopes() -> None:
    run = AttributionRun.open(run_id="run-scope", session_id="session-tool")

    def scoped_draft(
        label: str, locator: str, scope: dict[str, object]
    ) -> EvidenceDraft:
        return EvidenceDraft(
            source="quant",
            kind="observation",
            label=label,
            display_value="HKD 10.00",
            quantity={
                "decimal_value": Decimal("10.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
            source_revision="ledger-v1",
            locator=locator,
            metadata={
                "scope_payload": canonical_scope_payload(scope),
                "scope_fingerprint": scope["scope_fingerprint"],
            },
        )

    scope_a = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-scope",
            "entity_scope": "ledger:ledger-scope",
            "range": "a",
        }
    )
    scope_b = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-scope",
            "entity_scope": "ledger:ledger-scope",
            "range": "b",
        }
    )

    (first,) = run.ingest_tool_result(
        call_id="call-first",
        tool_name="quant_deep_scan",
        drafts=[scoped_draft("First", "metrics.first", scope_a)],
    )
    (second,) = run.ingest_tool_result(
        call_id="call-second",
        tool_name="quant_deep_scan",
        drafts=[scoped_draft("Second", "metrics.second", scope_b)],
    )
    output = EvidenceDraft(
        source="calc",
        kind="calculation",
        label="Difference",
        display_value="HKD 0.00",
        quantity={
            "decimal_value": Decimal("0.00"),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        },
        source_revision="calc-v1",
        locator="results.0.computed",
        derivation=EvidenceDerivationDraft(
            expression="x0 - x1",
            inputs=(
                EvidenceDerivationInput(alias=first.alias),
                EvidenceDerivationInput(alias=second.alias),
            ),
        ),
    )

    with pytest.raises(DerivationResolutionError, match="multiple financial"):
        run.ingest_tool_result(
            call_id="call-formula",
            tool_name="quant_eval_formula",
            drafts=[output],
        )

    with pytest.raises(DerivationResolutionError, match="does not inherit"):
        run.ingest_tool_result(
            call_id="call-comparison-missing-scope",
            tool_name="quant_eval_formula",
            drafts=[
                output.model_copy(update={"metadata": {"scope_relation": "comparison"}})
            ],
        )

    comparison_scope = formula_scope_payload([scope_a, scope_b], relation="comparison")
    assert comparison_scope is not None
    run.ingest_tool_result(
        call_id="call-comparison",
        tool_name="quant_eval_formula",
        drafts=[
            output.model_copy(
                update={
                    "metadata": {
                        "scope_relation": "comparison",
                        "scope_payload": canonical_scope_payload(comparison_scope),
                        "scope_fingerprint": comparison_scope["scope_fingerprint"],
                    }
                }
            )
        ],
    )
    assert len(run.freeze().formulas) == 1


def test_formula_tool_retains_expression_without_claiming_resolved_inputs() -> None:
    output = _attach_evidence(
        "quant_eval_formula",
        {
            "results": [
                {
                    "ok": True,
                    "formula": "net_worth - total_liabilities",
                    "computed": "80.00",
                }
            ]
        },
    )

    draft = output["evidence"][0]
    assert draft["kind"] == "observation"
    assert draft["metadata"]["unresolved_derivation"] == {
        "expression": "net_worth - total_liabilities",
        "evaluator_version": "decimal-expression-v1",
        "input_names": ["net_worth", "total_liabilities"],
        "unresolved_reason": "input_evidence_not_materialized",
    }


def test_period_comparison_evidence_preserves_producer_scope_and_lineage() -> None:
    payload = {
        "income_breakdown": {
            "currency": "HKD",
            "period": "2026-05-01_to_2026-07-29",
            "start_date": "2026-05-01",
            "end_date": "2026-07-29",
            "total_income": "97453.97",
            "sources": [],
            "comparison": {
                "compare_to": "prev_period",
                "current_start_date": "2026-05-01",
                "current_end_date": "2026-07-29",
                "previous_start_date": "2026-01-31",
                "previous_end_date": "2026-04-30",
                "prev_total": "122876.38",
                "change_amount": "-25422.41",
                "change_pct": "-20.69",
            },
        },
        "expense_breakdown": {
            "currency": "HKD",
            "period": "2026-05-01_to_2026-07-29",
            "start_date": "2026-05-01",
            "end_date": "2026-07-29",
            "total_expense": "92963.09",
            "categories": [],
            "comparison": {
                "compare_to": "prev_period",
                "current_start_date": "2026-05-01",
                "current_end_date": "2026-07-29",
                "previous_start_date": "2026-01-31",
                "previous_end_date": "2026-04-30",
                "prev_total": "109793.46",
                "change_amount": "-16830.37",
                "change_pct": "-15.33",
            },
        },
    }

    observations = extract_quant_evidence(payload)
    by_locator = {item.locator: item for item in observations}

    assert by_locator[
        "income_breakdown.comparison.prev_total"
    ].numeric_value == Decimal("122876.38")
    assert (
        by_locator["income_breakdown.comparison.prev_total"].period_id
        == "2026-01-31/2026-04-30"
    )
    assert by_locator[
        "income_breakdown.comparison.change_amount"
    ].numeric_value == Decimal("-25422.41")
    assert (
        by_locator["income_breakdown.comparison.change_pct"].display_value == "-20.69%"
    )
    assert by_locator[
        "expense_breakdown.comparison.change_pct"
    ].numeric_value == Decimal("-15.33")
    assert all(
        by_locator[locator].period_id
        == "2026-05-01/2026-07-29::vs::2026-01-31/2026-04-30"
        for locator in (
            "income_breakdown.comparison.change_amount",
            "income_breakdown.comparison.change_pct",
            "expense_breakdown.comparison.change_amount",
            "expense_breakdown.comparison.change_pct",
        )
    )

    run = AttributionRun.open(
        run_id="run-period-comparison",
        session_id="session-period-comparison",
    )
    run.ingest_tool_result(
        call_id="call-period-comparison",
        tool_name="quant_period_comparison",
        drafts=observations_to_evidence(
            observations,
            source_revision="comparison-r1",
        ),
    )
    snapshot = run.freeze()
    evidence_by_id = {item.evidence_id: item for item in snapshot.evidence}
    formula_by_locator = {
        evidence_by_id[formula.output_evidence_id].locator: formula
        for formula in snapshot.formulas
    }

    assert set(formula_by_locator) == {
        "income_breakdown.comparison.change_amount",
        "income_breakdown.comparison.change_pct",
        "expense_breakdown.comparison.change_amount",
        "expense_breakdown.comparison.change_pct",
    }
    for prefix in ("income_breakdown", "expense_breakdown"):
        expected_inputs = {
            f"{prefix}.total_{'income' if prefix.startswith('income') else 'expense'}",
            f"{prefix}.comparison.prev_total",
        }
        for suffix in ("change_amount", "change_pct"):
            formula = formula_by_locator[f"{prefix}.comparison.{suffix}"]
            assert {
                evidence_by_id[evidence_id].locator
                for evidence_id in formula.input_evidence_ids
            } == expected_inputs


def test_monthly_income_and_expense_trends_have_row_level_evidence_identity() -> None:
    observations = extract_quant_evidence(
        {
            "reporting_currency": "HKD",
            "cash_flow_window": {
                "start_date": "2026-05-01",
                "end_date": "2026-07-31",
            },
            "cash_flow": [
                {
                    "period": "2026-05",
                    "income": "90.00",
                    "expense": "70.00",
                    "net": "20.00",
                },
                {
                    "period": "2026-06",
                    "income": "100.00",
                    "expense": "80.00",
                    "net": "20.00",
                },
                {
                    "period": "2026-07",
                    "income": "110.00",
                    "expense": "90.00",
                    "net": "20.00",
                    "is_partial": True,
                },
            ],
            "cash_flow_summary": {
                "income_total": "300.00",
                "expense_total": "240.00",
                "net_total": "60.00",
                "month_count": 3,
            },
            "income_breakdown": {
                "currency": "HKD",
                "period": "2026-05-01_to_2026-07-29",
                "total_income": "300.00",
                "sources": [],
                "trend": [
                    {"period": "2026-05", "amount": "90.00"},
                    {"period": "2026-06", "amount": "100.00"},
                    {"period": "2026-07", "amount": "110.00"},
                ],
            },
            "expense_breakdown": {
                "currency": "HKD",
                "period": "2026-05-01_to_2026-07-29",
                "total_expense": "240.00",
                "categories": [],
                "trend": [
                    {"period": "2026-05", "amount": "70.00"},
                    {"period": "2026-06", "amount": "80.00"},
                    {"period": "2026-07", "amount": "90.00"},
                ],
            },
        }
    )

    by_locator = {item.locator: item for item in observations}
    for index, period in enumerate(("2026-05", "2026-06", "2026-07")):
        income = by_locator[f"income_breakdown.trend.{index}.amount"]
        expense = by_locator[f"expense_breakdown.trend.{index}.amount"]
        assert income.temporal_scope == period
        assert income.period_id == period
        assert income.measure == "cash_flow_amount"
        assert income.metric_id == "monthly_income"
        assert expense.temporal_scope == period
        assert expense.period_id == period
        assert expense.measure == "cash_flow_amount"
        assert expense.metric_id == "monthly_expense"
        assert by_locator[f"cash_flow.{index}.income"].period_id == period
        assert by_locator[f"cash_flow.{index}.expense"].period_id == period
        assert by_locator[f"cash_flow.{index}.income"].measure == "cash_flow_amount"
        assert by_locator[f"cash_flow.{index}.expense"].measure == "cash_flow_amount"
        assert by_locator[f"cash_flow.{index}.net"].measure == "cash_flow_amount"
    assert by_locator["cash_flow_summary.net_total"].numeric_value == Decimal("60.00")
    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" not in _formula_issue_codes(
        observations,
        run_id="cash-flow-quantity-identity",
    )


def test_category_period_comparison_materializes_ranked_change_evidence() -> None:
    from vestry.agents.quant.tools import _category_period_comparison

    comparisons = _category_period_comparison(
        current=[
            {
                "category_id": "dining",
                "name": "餐饮",
                "path": "餐饮",
                "amount": 150,
                "percentage": 30,
            },
            {
                "category_id": "social",
                "name": "社交",
                "path": "社交",
                "amount": 80,
                "percentage": 16,
            },
        ],
        previous=[
            {
                "category_id": "dining",
                "name": "餐饮",
                "path": "餐饮",
                "amount": 100,
                "percentage": 25,
            },
            {
                "category_id": "social",
                "name": "社交",
                "path": "社交",
                "amount": 20,
                "percentage": 5,
            },
        ],
        limit=10,
    )

    assert [item["category_id"] for item in comparisons] == ["social", "dining"]
    dining = next(item for item in comparisons if item["category_id"] == "dining")
    assert dining["change_amount"] == 50.0
    assert dining["change_pct"] == 50.0
    assert dining["share_change_points"] == 5.0

    observations = extract_quant_evidence(
        {
            "expense_breakdown": {
                "currency": "HKD",
                "period": "2026-05-01_to_2026-07-31",
                "start_date": "2026-05-01",
                "end_date": "2026-07-31",
                "total_expense": "500.00",
                "categories": [
                    {
                        "category_id": item["category_id"],
                        "name": item["name"],
                        "path": item["path"],
                        "amount": item["current_amount"],
                        "percentage": item["current_percentage"],
                    }
                    for item in comparisons
                ],
                "comparison": {
                    "compare_to": "prev_period",
                    "current_start_date": "2026-05-01",
                    "current_end_date": "2026-07-31",
                    "previous_start_date": "2026-01-29",
                    "previous_end_date": "2026-04-30",
                    "prev_total": "400.00",
                    "change_amount": "100.00",
                    "change_pct": "25.00",
                    "categories": comparisons,
                },
            }
        }
    )
    by_locator = {item.locator: item for item in observations}
    base = "expense_breakdown.comparison.categories.dining"
    assert by_locator[
        "expense_breakdown.categories.dining.amount"
    ].numeric_value == Decimal("150")
    assert by_locator[
        "expense_breakdown.categories.dining.share_pct"
    ].numeric_value == Decimal("30.0")
    assert by_locator[f"{base}.previous_amount"].numeric_value == Decimal("100")
    assert by_locator[f"{base}.change_amount"].numeric_value == Decimal("50")
    assert by_locator[f"{base}.change_pct"].numeric_value == Decimal("50")
    assert by_locator[f"{base}.previous_percentage"].numeric_value == Decimal("25")

    run = AttributionRun.open(
        run_id="run-category-period-comparison",
        session_id="session-category-period-comparison",
    )
    run.ingest_tool_result(
        call_id="call-category-period-comparison",
        tool_name="quant_get_expenses",
        drafts=observations_to_evidence(
            observations,
            source_revision="category-comparison-v1",
        ),
    )
    evidence_by_id = {item.evidence_id: item for item in run.freeze().evidence}
    formula_locators = {
        evidence_by_id[formula.output_evidence_id].locator
        for formula in run.freeze().formulas
    }
    assert {
        f"{base}.change_amount",
        f"{base}.change_pct",
        f"{base}.previous_percentage",
    } <= formula_locators
    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" not in _formula_issue_codes(
        observations,
        run_id="category-comparison-quantity-identity",
    )


def test_category_trailing_average_materializes_replayable_comparison_evidence(
) -> None:
    observations = extract_quant_evidence(
        {
            "expense_breakdown": {
                "currency": "HKD",
                "period": "this_month",
                "start_date": "2026-09-01",
                "end_date": "2026-09-10",
                "total_expense": "450",
                "categories": [
                    {
                        "category_id": "dining",
                        "name": "Dining",
                        "path": "Dining",
                        "amount": "300",
                        "percentage": "66.67",
                    }
                ],
                "comparison": {
                    "compare_to": "calendar_month",
                    "alignment": "calendar_month_to_date",
                    "current_start_date": "2026-09-01",
                    "current_end_date": "2026-09-10",
                    "previous_start_date": "2026-08-01",
                    "previous_end_date": "2026-08-10",
                    "prev_total": "300",
                    "change_amount": "150",
                    "change_pct": "50",
                    "trailing_months": 3,
                    "trailing_average": "240",
                    "change_from_trailing_average": "210",
                    "change_from_trailing_average_pct": "87.5",
                    "current_period_state": "partial",
                    "trailing_periods": [
                        {
                            "start_date": "2026-08-01",
                            "end_date": "2026-08-10",
                            "amount": "300",
                        },
                        {
                            "start_date": "2026-07-01",
                            "end_date": "2026-07-10",
                            "amount": "210",
                        },
                        {
                            "start_date": "2026-06-01",
                            "end_date": "2026-06-10",
                            "amount": "210",
                        },
                    ],
                    "categories": [
                        {
                            "category_id": "dining",
                            "name": "Dining",
                            "path": "Dining",
                            "category_view": "full_path",
                            "current_amount": "300",
                            "previous_amount": "200",
                            "change_amount": "100",
                            "change_pct": "50",
                            "current_percentage": "66.67",
                            "previous_percentage": "66.67",
                            "share_change_points": "0",
                            "trailing_average": "130",
                            "change_from_trailing_average": "170",
                            "change_from_trailing_average_pct": "130.77",
                            "trailing_periods": [
                                {
                                    "start_date": "2026-08-01",
                                    "end_date": "2026-08-10",
                                    "amount": "200",
                                },
                                {
                                    "start_date": "2026-07-01",
                                    "end_date": "2026-07-10",
                                    "amount": "100",
                                },
                                {
                                    "start_date": "2026-06-01",
                                    "end_date": "2026-06-10",
                                    "amount": "90",
                                },
                            ],
                        }
                    ],
                },
            }
        }
    )

    by_locator = {item.locator: item for item in observations}
    base = "expense_breakdown.comparison.categories.dining"
    assert by_locator[
        "expense_breakdown.comparison.trailing_average"
    ].numeric_value == Decimal("240")
    assert by_locator[
        "expense_breakdown.comparison.change_from_trailing_average"
    ].numeric_value == Decimal("210")
    assert by_locator[f"{base}.trailing_average"].numeric_value == Decimal("130")
    assert by_locator[
        f"{base}.change_from_trailing_average"
    ].numeric_value == Decimal("170")
    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" not in _formula_issue_codes(
        observations,
        run_id="category-trailing-average-quantity-identity",
    )


def test_period_comparison_omits_undefined_rate_when_previous_total_is_zero() -> None:
    observations = extract_quant_evidence(
        {
            "income_breakdown": {
                "currency": "HKD",
                "period": "2026-05-01_to_2026-07-29",
                "start_date": "2026-05-01",
                "end_date": "2026-07-29",
                "total_income": "100.00",
                "sources": [],
                "comparison": {
                    "compare_to": "prev_period",
                    "current_start_date": "2026-05-01",
                    "current_end_date": "2026-07-29",
                    "previous_start_date": "2026-01-31",
                    "previous_end_date": "2026-04-30",
                    "prev_total": "0.00",
                    "change_amount": "100.00",
                    "change_pct": "0.00",
                },
            }
        }
    )

    locators = {item.locator for item in observations}
    assert "income_breakdown.comparison.prev_total" in locators
    assert "income_breakdown.comparison.change_amount" in locators
    assert "income_breakdown.comparison.change_pct" not in locators


@pytest.mark.asyncio
async def test_formula_tool_uses_only_attributed_inputs_and_typed_conversion() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, _avg_monthly_expense: float = 0.0):
            raise AssertionError("formula calculator must not read the ledger")

    payload = await quant_eval_formula_impl(
        SimpleNamespace(sql_repo=_Repo()),
        formulas=[
            {
                "label": "Liquid share",
                "formula": "liquid_assets / net_worth * percent_scale",
                "unit": "percentage",
            }
        ],
        extra_context={
            "liquid_assets": {
                "value": "50.00",
                "evidence_alias": "e_11111111111111111111",
            },
            "net_worth": {
                "value": "100.00",
                "evidence_alias": "e_22222222222222222222",
            },
            "percent_scale": {
                "value": 100,
                "dimension": "scalar",
                "provenance": "unit_conversion",
                "conversion": "ratio_to_percentage",
            },
        },
        _quantity_context={
            "liquid_assets": {
                "decimal_value": Decimal("50.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
            "net_worth": {
                "decimal_value": Decimal("100.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
        },
    )
    attached = _attach_evidence("quant_eval_formula", payload)
    drafts = [
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    ]
    run = AttributionRun.open(run_id="run-formula", session_id="session-tool")
    premise_handles = run.ingest_tool_result(
        call_id="call-balance",
        tool_name="quant_get_balance",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label=name,
                display_value=f"HKD {value}",
                quantity={
                    "decimal_value": Decimal(value),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="balance-v1",
                locator=f"balance.{name}",
            )
            for name, value in (("liquid_assets", "50.00"), ("net_worth", "100.00"))
        ],
    )
    premise_aliases = {
        "liquid_assets": premise_handles[0].alias,
        "net_worth": premise_handles[1].alias,
    }
    for formula_input in payload["results"][0]["inputs"]:
        if formula_input["name"] in premise_aliases:
            formula_input["evidence_alias"] = premise_aliases[formula_input["name"]]
    attached = _attach_evidence("quant_eval_formula", payload)
    drafts = [
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    ]
    handles = run.ingest_tool_result(
        call_id="call-formula",
        tool_name="quant_eval_formula",
        drafts=drafts,
    )
    snapshot = run.freeze()

    assert [item.source for item in snapshot.evidence[-2:]] == ["calc", "calc"]
    assert snapshot.evidence[-1].quantity is not None
    assert snapshot.evidence[-1].quantity.decimal_value == Decimal("50.00")
    assert snapshot.evidence[-1].quantity.canonical_unit == "percent"
    assert snapshot.formulas[0].expression == "x0 / x1 * x2"
    assert snapshot.formulas[0].input_evidence_ids == (
        premise_handles[0].evidence_id,
        premise_handles[1].evidence_id,
        handles[0].evidence_id,
    )
    assert snapshot.formulas[0].output_evidence_id == handles[1].evidence_id


@pytest.mark.asyncio
async def test_formula_tool_resolves_external_input_by_current_evidence_alias() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, avg_monthly_expense: float = 0.0):
            del avg_monthly_expense
            return {
                "net_worth": "100.00",
                "total_assets": "100.00",
                "total_liabilities": "0.00",
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": "100.00"},
            }

    run = AttributionRun.open(run_id="run-external", session_id="session-tool")
    input_handle = run.ingest_tool_result(
        call_id="call-expense",
        tool_name="quant_get_expenses",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Total expense",
                display_value="HKD 900.00",
                quantity={
                    "decimal_value": Decimal("900.00"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="expense-v1",
                locator="expenses.total",
            )
        ],
    )[0]
    payload = await quant_eval_formula_impl(
        SimpleNamespace(sql_repo=_Repo()),
        formulas=[
            {
                "label": "Daily expense",
                "formula": "total_expense / remaining_days",
                "unit": "currency",
                "currency": "HKD",
                "per_unit": "day",
            }
        ],
        extra_context={
            "total_expense": {
                "value": "900.00",
                "evidence_alias": input_handle.alias,
            },
            "remaining_days": {
                "value": 30,
                "dimension": "day",
                "provenance": "analysis_horizon",
                "start_date": "2026-07-01",
                "end_date": "2026-07-30",
                "day_count": "inclusive",
            },
        },
        _quantity_context={
            "total_expense": {
                "decimal_value": Decimal("900.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            }
        },
    )
    attached = _attach_evidence("quant_eval_formula", payload)
    formula_handles = run.ingest_tool_result(
        call_id="call-daily",
        tool_name="quant_eval_formula",
        drafts=[
            EvidenceDraft.model_validate_json(json.dumps(item))
            for item in attached["evidence"]
        ],
    )
    output_handle = formula_handles[-1]
    snapshot = run.freeze()

    assert snapshot.formulas[0].input_evidence_ids[0] == input_handle.evidence_id
    assert snapshot.formulas[0].output_evidence_id == output_handle.evidence_id
    assert snapshot.evidence[-1].quantity is not None
    assert snapshot.evidence[-1].quantity.decimal_value == Decimal("30.00")


@pytest.mark.asyncio
async def test_growth_batch_survives_evidence_and_guardian_pipeline() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    run = AttributionRun.open(run_id="run-growth", session_id="session-growth")
    names_and_values = (
        ("q1_income", "126000.00"),
        ("q2_income", "143000.00"),
        ("q1_expense", "101285.41"),
        ("q2_expense", "114483.76"),
    )
    input_handles = run.ingest_tool_result(
        call_id="call-quarterly-inputs",
        tool_name="quant_get_cashflow",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label=name,
                display_value=f"HKD {Decimal(value):,.2f}",
                quantity={
                    "decimal_value": Decimal(value),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="quarterly-v1",
                locator=f"quarterly.{name}",
            )
            for name, value in names_and_values
        ],
    )
    extra_context = {
        name: {"value": value, "evidence_alias": handle.alias}
        for (name, value), handle in zip(
            names_and_values,
            input_handles,
            strict=True,
        )
    }
    extra_context["percent_scale"] = {
        "value": 100,
        "dimension": "scalar",
        "provenance": "unit_conversion",
        "conversion": "ratio_to_percentage",
    }
    quantity_context = {
        name: {
            "decimal_value": Decimal(value),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        }
        for name, value in names_and_values
    }
    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "label": "Income growth",
                "formula": "(q2_income - q1_income) / q1_income * percent_scale",
                "unit": "percentage",
            },
            {
                "label": "Expense growth",
                "formula": "(q2_expense - q1_expense) / q1_expense * percent_scale",
                "unit": "percentage",
            },
            {
                "label": "Income gain absorbed by spending",
                "formula": (
                    "(q2_expense - q1_expense) / "
                    "(q2_income - q1_income) * percent_scale"
                ),
                "unit": "percentage",
            },
            {
                "label": "Q2 net savings",
                "formula": "q2_income - q2_expense",
                "unit": "currency",
                "currency": "HKD",
            },
            {
                "label": "Net savings improvement",
                "formula": ("(q2_income - q2_expense) - (q1_income - q1_expense)"),
                "unit": "currency",
                "currency": "HKD",
            },
        ],
        extra_context=extra_context,
        _quantity_context=quantity_context,
    )
    attached = _attach_evidence("quant_eval_formula", payload)
    output_handles = run.ingest_tool_result(
        call_id="call-growth-formulas",
        tool_name="quant_eval_formula",
        drafts=[
            EvidenceDraft.model_validate_json(json.dumps(item))
            for item in attached["evidence"]
        ],
    )
    answer = AnswerAttributor.compile(
        raw_markdown="; ".join(
            f"结果 [value:{handle.alias}]" for handle in output_handles
        ),
        evidence=run.freeze(),
    )

    report = GuardianAgent().validate(answer)

    assert len(answer.attribution.formulas) == 5
    assert report.is_valid is True, report.issues
    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" not in {
        issue.code for issue in report.issues
    }


@pytest.mark.asyncio
async def test_formula_tool_rejects_unattributed_extra_context_number() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, avg_monthly_expense: float = 0.0):
            del avg_monthly_expense
            return {
                "net_worth": "100.00",
                "total_assets": "100.00",
                "total_liabilities": "0.00",
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": "100.00"},
            }

    payload = await quant_eval_formula_impl(
        SimpleNamespace(sql_repo=_Repo()),
        formulas=[{"formula": "total_expense / 30"}],
        extra_context={"total_expense": 900},
    )

    assert payload["results"][0]["ok"] is False
    assert payload["results"][0]["error_code"] == "formula_input_proof_failed"


@pytest.mark.asyncio
async def test_formula_tool_rejects_ambiguous_horizon_and_invalid_per_unit() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    alias = "e_11111111111111111111"
    quantity_context = {
        "amount": {
            "decimal_value": Decimal("900.00"),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        }
    }
    invalid_horizon = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "formula": "amount / remaining_days",
                "unit": "currency",
                "currency": "HKD",
                "per_unit": "day",
            }
        ],
        extra_context={
            "amount": {"value": "900.00", "evidence_alias": alias},
            "remaining_days": {
                "value": 10,
                "dimension": "day",
                "provenance": "analysis_horizon",
                "start_date": "2026-07-22",
                "end_date": "2026-07-31",
            },
        },
        _quantity_context=quantity_context,
    )
    assert invalid_horizon["results"][0]["ok"] is False
    assert invalid_horizon["results"][0]["error_code"] == "formula_input_proof_failed"

    invalid_per_unit = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "formula": "amount / amount",
                "unit": "percentage",
                "per_unit": "day",
            }
        ],
        extra_context={
            "amount": {"value": "900.00", "evidence_alias": alias},
        },
        _quantity_context=quantity_context,
    )
    assert invalid_per_unit["results"][0]["ok"] is False
    assert (
        invalid_per_unit["results"][0]["error_code"]
        == "formula_output_per_unit_invalid"
    )


@pytest.mark.asyncio
async def test_formula_normalizes_full_calendar_months_before_comparison() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    alias = "e_11111111111111111111"
    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "label": "Monthly change",
                "formula": (
                    "last_month_total / last_month_horizon "
                    "- trailing_total / trailing_horizon"
                ),
                "unit": "currency",
                "currency": "HKD",
                "per_unit": "month",
            }
        ],
        extra_context={
            "last_month_total": {"value": "300", "evidence_alias": alias},
            "trailing_total": {"value": "600", "evidence_alias": alias},
            "last_month_horizon": {
                "value": 1,
                "dimension": "month",
                "provenance": "analysis_horizon",
                "start_date": "2026-08-01",
                "end_date": "2026-08-31",
                "month_count": "complete_calendar_months",
            },
            "trailing_horizon": {
                "value": 3,
                "dimension": "month",
                "provenance": "analysis_horizon",
                "start_date": "2026-06-01",
                "end_date": "2026-08-31",
                "month_count": "complete_calendar_months",
            },
        },
        _quantity_context={
            "last_month_total": {
                "decimal_value": Decimal("300"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "measure": "cash_flow_amount",
            },
            "trailing_total": {
                "decimal_value": Decimal("600"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "measure": "cash_flow_amount",
            },
        },
    )

    result = payload["results"][0]
    assert result["ok"] is True
    assert result["computed"] == "100"
    assert result["per_unit"] == "month"


@pytest.mark.asyncio
async def test_formula_identity_error_returns_actual_expected_and_correction() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "formula": "month_total - monthly_average",
                "unit": "currency",
                "currency": "HKD",
            }
        ],
        extra_context={
            "month_total": {
                "value": "300",
                "evidence_alias": "e_11111111111111111111",
            },
            "monthly_average": {
                "value": "200",
                "evidence_alias": "e_22222222222222222222",
            },
        },
        _quantity_context={
            "month_total": {
                "decimal_value": Decimal("300"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "measure": "cash_flow_amount",
            },
            "monthly_average": {
                "decimal_value": Decimal("200"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "per_unit": "month",
                "measure": "cash_flow_amount",
            },
        },
    )

    result = payload["results"][0]
    assert result["ok"] is False
    assert result["error_code"] == "formula_quantity_identity_mismatch"
    assert result["actual_identity"]["operands"][0]["per_unit"] is None
    assert result["actual_identity"]["operands"][1]["per_unit"] == "month"
    assert result["expected_identity"]["per_unit"] is None
    assert result["available_corrections"] == [
        "normalize_period_totals_to_the_same_calendar_unit_before_addition_or_subtraction"
    ]


@pytest.mark.asyncio
async def test_formula_tool_publishes_structured_failure_without_evidence() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    scoped = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-partial",
            "entity_scope": "ledger:ledger-partial",
            "range": "2026-07",
        }
    )
    quantity_context = {
        name: {
            "decimal_value": Decimal(value),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        }
        for name, value in (("scoped_amount", "900"), ("unscoped_amount", "100"))
    }
    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "formula": "scoped_amount - unscoped_amount",
                "unit": "currency",
                "currency": "HKD",
            }
        ],
        extra_context={
            "scoped_amount": {
                "value": 900,
                "evidence_alias": "e_11111111111111111111",
            },
            "unscoped_amount": {
                "value": 100,
                "evidence_alias": "e_22222222222222222222",
            },
        },
        _quantity_context=quantity_context,
        _scope_context={
            "scoped_amount": {
                "semantic_role": "observation",
                "scope_payload": canonical_scope_payload(scoped),
                "scope_fingerprint": scoped["scope_fingerprint"],
            },
            "unscoped_amount": {
                "semantic_role": "observation",
                "scope_payload": None,
                "scope_fingerprint": None,
            },
        },
    )

    assert payload["results"][0]["ok"] is False
    assert payload["results"][0]["error_code"] == "formula_scope_mismatch"
    assert payload["batch_status"] == "failed"
    assert payload["error"] is True
    assert payload["error_code"] == "formula_batch_failed"
    attached = _attach_evidence("quant_eval_formula", payload)

    assert attached["results"] == payload["results"]
    assert attached.get("evidence") in (None, [])
    outcome = ToolOutcome.from_handler_output(
        tool_name="quant_eval_formula",
        output=attached,
        read_only=True,
    )
    assert outcome.kind is ToolOutcomeKind.HANDLER_FAILED
    assert outcome.event_status == "error"
    assert outcome.error_code == "formula_batch_failed"


@pytest.mark.asyncio
async def test_formula_tool_applies_source_bound_threshold_to_scoped_observation() -> (
    None
):
    from vestry.agents.quant.tools import quant_eval_formula_impl

    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-threshold",
            "entity_scope": "ledger:ledger-threshold",
            "range": "2026-07",
        }
    )
    run = AttributionRun.open(
        run_id="run-threshold-formula",
        session_id="session-threshold-formula",
    )
    income, target = run.ingest_tool_result(
        call_id="call-threshold-inputs",
        tool_name="quant_get_cashflow",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Monthly income",
                display_value="HKD 40,000.00",
                quantity={
                    "decimal_value": Decimal("40000"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="cashflow-v1",
                locator="cashflow.income",
                metadata={
                    "scope_payload": canonical_scope_payload(scope),
                    "scope_fingerprint": scope["scope_fingerprint"],
                },
            ),
            EvidenceDraft(
                source="user",
                source_authority="historical_profile",
                kind="fact",
                label="Savings-rate target",
                display_value="15%",
                quantity={
                    "decimal_value": Decimal("15"),
                    "dimension": "percentage",
                    "canonical_unit": "percent",
                    "semantic_role": "policy_threshold",
                },
                source_revision="profile-v1",
                locator="profile.savings_rate_target",
            ),
        ],
    )

    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "label": "Monthly savings target",
                "formula": "income * target_rate / percent_scale",
                "unit": "currency",
                "currency": "HKD",
            }
        ],
        extra_context={
            "income": {"value": 40000, "evidence_alias": income.alias},
            "target_rate": {"value": 15, "evidence_alias": target.alias},
            "percent_scale": {
                "value": 100,
                "dimension": "scalar",
                "provenance": "unit_conversion",
                "conversion": "ratio_to_percentage",
            },
        },
        _quantity_context={
            "income": {
                "decimal_value": Decimal("40000"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
            "target_rate": {
                "decimal_value": Decimal("15"),
                "dimension": "percentage",
                "canonical_unit": "percent",
                "semantic_role": "policy_threshold",
            },
        },
        _scope_context={
            "income": {
                "semantic_role": "observation",
                "scope_payload": canonical_scope_payload(scope),
                "scope_fingerprint": scope["scope_fingerprint"],
            },
            "target_rate": {
                "semantic_role": "policy_threshold",
                "scope_payload": None,
                "scope_fingerprint": None,
            },
        },
    )

    assert payload["batch_status"] == "success"
    assert payload["results"][0]["computed"] == "6000"
    assert payload["results"][0]["derived_scope"]["ledger_id"] == (
        "ledger-threshold"
    )
    attached = _attach_evidence("quant_eval_formula", payload)
    handles = run.ingest_tool_result(
        call_id="call-threshold-formula",
        tool_name="quant_eval_formula",
        drafts=[
            EvidenceDraft.model_validate_json(json.dumps(item))
            for item in attached["evidence"]
        ],
    )
    snapshot = run.freeze()

    assert snapshot.evidence[-2].quantity is not None
    assert snapshot.evidence[-2].quantity.semantic_role == "formula_constant"
    assert snapshot.evidence[-1].metadata["scope_payload"]["ledger_id"] == (
        "ledger-threshold"
    )
    assert snapshot.formulas[-1].input_evidence_ids == (
        income.evidence_id,
        target.evidence_id,
        handles[0].evidence_id,
    )


@pytest.mark.asyncio
async def test_formula_tool_divides_currency_total_by_evidence_backed_count() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "formula": "kiona_total / activity_date_count",
                "unit": "currency",
                "currency": "HKD",
                "label": "Average spend per transaction activity date",
            }
        ],
        extra_context={
            "kiona_total": {
                "value": 3792.75,
                "evidence_alias": "e_11111111111111111111",
            },
            "activity_date_count": {
                "value": 3,
                "evidence_alias": "e_22222222222222222222",
            },
        },
        _quantity_context={
            "kiona_total": {
                "decimal_value": Decimal("3792.75"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
            "activity_date_count": {
                "decimal_value": Decimal("3"),
                "dimension": "count",
                "canonical_unit": "count",
            },
        },
    )

    assert payload["results"][0]["ok"] is True
    assert payload["results"][0]["computed"] == "1264.25"


def test_attribution_run_rejects_partial_scope_even_if_handler_is_bypassed() -> None:
    run = AttributionRun.open(run_id="run-partial", session_id="session-partial")
    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-partial",
            "entity_scope": "ledger:ledger-partial",
            "range": "2026-07",
        }
    )
    handles = run.ingest_tool_result(
        call_id="call-inputs",
        tool_name="quant_get_expenses",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label=label,
                display_value=f"HKD {value}",
                quantity={
                    "decimal_value": Decimal(value),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="partial-v1",
                locator=f"values.{index}",
                metadata=(
                    {
                        "scope_payload": canonical_scope_payload(scope),
                        "scope_fingerprint": scope["scope_fingerprint"],
                    }
                    if index == 0
                    else {}
                ),
            )
            for index, (label, value) in enumerate(
                (("Scoped", "900"), ("Unscoped", "100"))
            )
        ],
    )
    output = EvidenceDraft(
        source="calc",
        kind="calculation",
        label="Difference",
        display_value="HKD 800.00",
        quantity={
            "decimal_value": Decimal("800"),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        },
        source_revision="partial-formula-v1",
        locator="results.0.computed",
        metadata={
            "scope_payload": canonical_scope_payload(scope),
            "scope_fingerprint": scope["scope_fingerprint"],
        },
        derivation=EvidenceDerivationDraft(
            expression="x0 - x1",
            inputs=tuple(
                EvidenceDerivationInput(alias=handle.alias) for handle in handles
            ),
        ),
    )

    with pytest.raises(DerivationResolutionError, match="scoped and unscoped"):
        run.ingest_tool_result(
            call_id="call-formula",
            tool_name="quant_eval_formula",
            drafts=[output],
        )


@pytest.mark.asyncio
async def test_formula_tool_withholds_dimensionally_invalid_result_evidence() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    class _Repo:
        async def get_net_worth(self, avg_monthly_expense: float = 0.0):
            del avg_monthly_expense
            return {
                "net_worth": "100.00",
                "total_assets": "100.00",
                "total_liabilities": "0.00",
                "reporting_currency": "HKD",
                "financial_structure": {"liquid_assets": "100.00"},
            }

    payload = await quant_eval_formula_impl(
        SimpleNamespace(sql_repo=_Repo()),
        formulas=[
            {
                "label": "Invalid savings projection",
                "formula": "expense / 21 * 31 - 16000",
                "unit": "currency",
                "currency": "HKD",
            },
            {
                "label": "Evidence-backed savings projection",
                "formula": "expense / elapsed_days * month_days - budget",
                "unit": "currency",
                "currency": "HKD",
            },
        ],
        extra_context={
            "expense": {
                "value": "900.00",
                "evidence_alias": "e_11111111111111111111",
            },
            "budget": {
                "value": "16000.00",
                "evidence_alias": "e_22222222222222222222",
            },
            "elapsed_days": {
                "value": 21,
                "dimension": "day",
                "provenance": "analysis_horizon",
                "start_date": "2026-07-01",
                "end_date": "2026-07-21",
                "day_count": "inclusive",
            },
            "month_days": {
                "value": 31,
                "dimension": "day",
                "provenance": "analysis_horizon",
                "start_date": "2026-07-01",
                "end_date": "2026-07-31",
                "day_count": "inclusive",
            },
        },
        _quantity_context={
            "expense": {
                "decimal_value": Decimal("900.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
            "budget": {
                "decimal_value": Decimal("16000.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
            },
        },
    )

    assert payload["results"][0]["ok"] is False
    assert payload["results"][0]["error_code"] == "formula_unattributed_numeric_literal"
    assert payload["results"][1]["ok"] is True
    attached = _attach_evidence("quant_eval_formula", payload)
    calculations = [
        item for item in attached["evidence"] if item["kind"] == "calculation"
    ]
    assert len(calculations) == 1
    assert calculations[0]["label"] == "Evidence-backed savings projection"


def test_tool_extraction_publishes_only_drafts_with_deterministic_revision() -> None:
    payload = {"balance": {"currency": "HKD", "net_worth": "123.40"}}

    first = _attach_evidence("quant_get_balance", payload)
    second = _attach_evidence("quant_get_balance", payload)

    assert "facts" not in first
    assert first["evidence"] == second["evidence"]
    draft = first["evidence"][0]
    assert draft["quantity"]["decimal_value"] == "123.40"
    assert draft["quantity"]["currency"] == "HKD"
    assert draft["source_revision"].startswith("sha256:")
    assert "numeric_value" not in draft


def test_source_revision_ignores_presentation_only_summary_changes() -> None:
    first = source_revision_for_tool_result(
        tool_name="balance",
        payload={"balance": "100.00", "summary": "Loaded"},
    )
    second = source_revision_for_tool_result(
        tool_name="balance",
        payload={"balance": "100.00", "summary": "Balance loaded"},
    )

    assert first == second


def test_ledger_reads_keep_ledger_as_the_direct_evidence_source() -> None:
    output = _attach_evidence(
        "ledger_accounts_read",
        {
            "accounts": [
                {
                    "name": "Operating",
                    "currency_code": "HKD",
                    "current_balance": "100.00",
                }
            ]
        },
    )

    assert output["evidence"][0]["source"] == "ledger"
    assert len(output["evidence"][0]["metadata"]["source_content_hash"]) == 64
    assert (
        output["evidence"][0]["metadata"]["source_canonicalization_version"]
        == "tool-result-json-v1"
    )


def test_unresolvable_observations_fail_closed_before_citation() -> None:
    from vestry.orchestrator.tools import evidence as evidence_registry

    config = evidence_registry.ToolEvidenceConfig(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="calc",
                    kind="ratio",
                    label="Missing ratio",
                    display_value="42.0%",
                    numeric_value=Decimal("42.0"),
                    unit="percent",
                    locator="metrics.missing_ratio",
                ),
                EvidenceObservation(
                    source="ledger",
                    kind="context",
                    label="Missing status",
                    display_value="Unavailable",
                    locator="health.missing_status",
                ),
            ],
        ),
    )
    previous = evidence_registry.TOOL_EVIDENCE_CONFIGS.get("__missing_proof__")
    evidence_registry.TOOL_EVIDENCE_CONFIGS["__missing_proof__"] = config
    try:
        with pytest.raises(ToolOutputContractError):
            evidence_registry._attach_evidence(
                "__missing_proof__",
                {"metrics": {}},
            )
    finally:
        if previous is None:
            evidence_registry.TOOL_EVIDENCE_CONFIGS.pop("__missing_proof__", None)
        else:
            evidence_registry.TOOL_EVIDENCE_CONFIGS["__missing_proof__"] = previous


def test_attachment_validates_scope_without_changing_source_hash() -> None:
    query_scope = {
        "ledger_id": "ledger-1",
        "entity_scope": "ledger:ledger-1",
        "start_date": "2026-07-01",
        "end_date": "2026-07-24",
        "timezone": "Asia/Hong_Kong",
    }
    spec = ToolEvidenceSpec(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="quant",
                    kind="metric",
                    label="Matched transactions",
                    display_value="3",
                    numeric_value=Decimal("3"),
                    unit="count",
                    locator="metrics.matched_count",
                    measure="transaction_count",
                )
            ],
        ),
        source_override="quant",
    )

    payload = {
        "query_scope": query_scope,
        "metrics": {"matched_count": 3},
    }
    source_hash = tool_result_payload_hash(
        tool_name="quant_scoped_read",
        payload=payload,
    )
    output = attach_tool_evidence("quant_scoped_read", payload, spec)

    expected_fingerprint = scope_fingerprint(query_scope)
    assert output["query_scope"] == query_scope
    assert "scope_fingerprint" not in output
    assert (
        tool_result_payload_hash(tool_name="quant_scoped_read", payload=output)
        == source_hash
    )
    draft = EvidenceDraft.model_validate_json(
        json.dumps(output["evidence"][0], ensure_ascii=False)
    )
    assert draft.metadata["scope_payload"] == query_scope
    assert draft.metadata["scope_fingerprint"] == expected_fingerprint
    assert draft.quantity is not None
    assert draft.quantity.entity_scope == "ledger:ledger-1"
    assert draft.quantity.temporal_scope == "2026-07-01/2026-07-24"


def test_attachment_keeps_replayable_derivation_without_materialized_output() -> None:
    spec = ToolEvidenceSpec(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="calc",
                    kind="derived",
                    label="Expense share",
                    display_value="25.0%",
                    numeric_value=Decimal("25.0"),
                    unit="percent",
                    locator="metrics.expense_share",
                    derivation={
                        "expression": "round(x0 / x1 * 100, 1)",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": "metrics.expense"},
                            {"locator": "metrics.total_expense"},
                        ),
                    },
                )
            ],
        ),
    )

    output = attach_tool_evidence(
        "quant_scoped_read",
        {
            "metrics": {
                "expense": "25.00",
                "total_expense": "100.00",
            }
        },
        spec,
    )

    draft = EvidenceDraft.model_validate_json(
        json.dumps(output["evidence"][0], ensure_ascii=False)
    )
    assert draft.kind == "calculation"
    assert draft.locator == "metrics.expense_share"
    assert draft.derivation is not None


def test_attachment_rejects_a_mismatched_scope_fingerprint() -> None:
    spec = ToolEvidenceSpec(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="quant",
                    kind="metric",
                    label="Balance",
                    display_value="HKD 1.00",
                    numeric_value=Decimal("1.00"),
                    unit="currency",
                    currency="HKD",
                    locator="balance",
                )
            ],
        ),
    )

    with pytest.raises(ValueError, match="query scope fingerprint"):
        attach_tool_evidence(
            "quant_scoped_read",
            {
                "query_scope": {
                    "ledger_id": "ledger-1",
                    "entity_scope": "ledger:ledger-1",
                    "as_of": "2026-07-24",
                    "scope_fingerprint": "0" * 64,
                },
                "balance": "1.00",
            },
            spec,
        )


def test_strict_financial_attachment_rejects_an_unresolved_locator() -> None:
    assert _evidence_spec_for_tool(
        "ledger_transactions_query"
    ).fail_on_unresolved_locator

    spec = ToolEvidenceSpec(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="ledger",
                    kind="metric",
                    label="Missing amount",
                    display_value="HKD 1.00",
                    numeric_value=Decimal("1.00"),
                    unit="currency",
                    currency="HKD",
                    locator="items.0.amount",
                )
            ],
        ),
        fail_on_unresolved_locator=True,
    )

    with pytest.raises(ValueError, match="does not resolve"):
        attach_tool_evidence("ledger_transactions_query", {"items": []}, spec)


def test_transaction_query_promotes_matched_count_with_canonical_scope() -> None:
    query_scope = make_ledger_transaction_query_scope(
        ledger_id="ledger-1",
        as_of=date(2026, 7, 25),
        timezone="Asia/Hong_Kong",
        start_date=date(2026, 2, 1),
        end_date=date(2026, 7, 25),
        transaction_types=["expense"],
        text_query="Kiona",
        text_match="contains",
        account_ids_any=[],
        category_ids_any=[],
        tags_any=[],
        currencies_any=[],
        amount_min=None,
        amount_max=None,
        sort_by="transaction_date",
        sort_direction="desc",
        cursor_offset=4,
        limit=20,
    )
    output = _attach_evidence(
        "ledger_transactions_query",
        {
            "availability": "available",
            "summary_text": "Transaction detail query completed.",
            "query_scope": query_scope,
            "scope_fingerprint": query_scope["scope_fingerprint"],
            "source_revision": "a" * 64,
            "match_frontier": {
                "algorithm": "ledger-transaction-frontier-v1",
                "source_revision": "a" * 64,
                "record_keys": ["tx-1", "tx-2", "tx-3", "tx-4"],
            },
            "items": [],
            "matched_count": 4,
            "returned_count": 0,
            "next_cursor": None,
            "has_more": False,
        },
    )

    count = next(
        item for item in output["evidence"] if item["locator"] == "matched_count"
    )
    assert count["display_value"] == "4"
    assert count["quantity"] == {
        "decimal_value": "4",
        "dimension": "count",
        "canonical_unit": "count",
        "currency": None,
        "per_unit": None,
        "temporal_scope": "2026-02-01/2026-07-25",
        "entity_scope": "ledger:ledger-1",
        "aggregation": None,
        "scenario_id": None,
        "measure": "transaction_count",
        "semantic_role": "observation",
        "semantic_key": {
            "metric_id": "transaction_count",
            "entity_id": "ledger:ledger-1",
            "period_id": "2026-02-01/2026-07-25",
            "aggregation": None,
            "scenario_id": None,
            "canonical_unit": "count",
        },
    }
    assert count["metadata"]["api_endpoint"] == "tool:ledger_transactions_query"
    assert count["metadata"]["scope_fingerprint"] == query_scope["scope_fingerprint"]


@pytest.mark.asyncio
async def test_runtime_handler_materializes_stable_evidence_without_value_dedupe() -> (
    None
):
    run = AttributionRun.open(run_id="run-tool", session_id="session-tool")
    draft_a = EvidenceDraft(
        source="quant",
        kind="fact",
        label="Opening balance",
        display_value="HKD 100.00",
        quantity={
            "decimal_value": Decimal("100.00"),
            "dimension": "currency",
            "canonical_unit": "HKD",
            "currency": "HKD",
        },
        source_revision="ledger-r7",
        locator="accounts.0.opening_balance",
        metadata={
            "source_content_hash": "a" * 64,
            "source_canonicalization_version": "tool-result-json-v1",
        },
    )
    draft_b = draft_a.model_copy(
        update={
            "label": "Closing balance",
            "locator": "accounts.0.closing_balance",
        }
    )

    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Balances loaded",
            "opening_balance": "100.00",
            "closing_balance": "100.00",
        }

    def _extract(_payload: dict[str, object]) -> list[EvidenceObservation]:
        return [
            EvidenceObservation(
                source=draft.source,
                kind="observation",
                label=draft.label,
                display_value=draft.display_value,
                numeric_value=(
                    draft.quantity.decimal_value if draft.quantity is not None else None
                ),
                unit="currency" if draft.quantity is not None else None,
                currency=(
                    draft.quantity.currency if draft.quantity is not None else None
                ),
                locator=(
                    "opening_balance"
                    if draft.label == "Opening balance"
                    else "closing_balance"
                ),
            )
            for draft in (draft_a, draft_b)
        ]

    snapshots = []
    proof_tasks = {}

    async def _capture_snapshot(snapshot):
        from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult

        snapshots.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"ledger_accounts_read": _handler},
        tool_defs=(
            ToolDef(
                name="ledger_accounts_read",
                input_schema={"type": "object", "properties": {}},
                handler=_handler,
                evidence=ToolEvidenceSpec(extractors=(_extract,)),
            ),
        ),
        attribution_run=run,
        source_snapshot_sink=_capture_snapshot,
        source_snapshot_tasks=proof_tasks,
        snapshot_user_id="user-1",
        snapshot_ledger_id="ledger-1",
    )

    first = (
        await handlers["ledger_accounts_read"](
            {}, call_id="call-7", _singleflight=False  # type: ignore[call-arg]
        )
    ).public_payload()
    retry = (
        await handlers["ledger_accounts_read"](
            {}, call_id="call-7", _singleflight=False  # type: ignore[call-arg]
        )
    ).public_payload()
    other_call = (
        await handlers["ledger_accounts_read"](
            {}, call_id="call-8", _singleflight=False  # type: ignore[call-arg]
        )
    ).public_payload()

    assert "facts" not in first
    assert len(first["evidence"]) == 2
    aliases = [entry["handle"]["alias"] for entry in first["evidence"]]
    assert len(set(aliases)) == 2
    assert all(alias.startswith("e_") for alias in aliases)
    assert [entry["handle"]["alias"] for entry in retry["evidence"]] == aliases
    assert [entry["item"]["evidence_id"] for entry in retry["evidence"]] == [
        entry["item"]["evidence_id"] for entry in first["evidence"]
    ]
    assert [entry["item"]["evidence_id"] for entry in other_call["evidence"]] != [
        entry["item"]["evidence_id"] for entry in first["evidence"]
    ]
    assert len(run.freeze().evidence) == 4
    assert "source_content_hash" not in first["evidence"][0]["item"]["metadata"]
    assert len(run.freeze().evidence[0].metadata["source_content_hash"]) == 64
    await asyncio.gather(*proof_tasks.values())
    assert [snapshot.call_id for snapshot in snapshots] == [
        "call-7",
        "call-8",
    ]
    assert all(snapshot.run_id == "run-tool" for snapshot in snapshots)
    assert all(snapshot.ledger_id == "ledger-1" for snapshot in snapshots)
    assert snapshots[0].payload_hash == snapshots[1].payload_hash


@pytest.mark.asyncio
async def test_runtime_handler_links_artifact_to_materialized_evidence_sources() -> (
    None
):
    run = AttributionRun.open(run_id="run-artifact", session_id="session-tool")
    draft = EvidenceDraft(
        source="quant",
        kind="fact",
        label="Balance",
        display_value="HKD 100.00",
        source_revision="ledger-r7",
        locator="accounts.0.balance",
    )

    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "balance": "100.00",
            "_artifacts": [
                {
                    "artifact_id": "artifact-1",
                    "kind": "table",
                    "mime_type": "application/json",
                    "data": {"rows": []},
                    "source_ids": [],
                }
            ],
        }

    def _extract(_payload: dict[str, object]) -> list[EvidenceObservation]:
        return [
            EvidenceObservation(
                source=draft.source,
                kind="observation",
                label=draft.label,
                display_value=draft.display_value,
                locator="balance",
            )
        ]

    output = (
        await build_runtime_tool_handlers(
            custom_tool_handlers={"quant_balance": _handler},
            tool_defs=(
                ToolDef(
                    name="quant_balance",
                    input_schema={"type": "object", "properties": {}},
                    handler=_handler,
                    evidence=ToolEvidenceSpec(extractors=(_extract,)),
                ),
            ),
            attribution_run=run,
        )["quant_balance"]({}, call_id="call-artifact")
    ).public_payload()

    source_id = run.freeze().evidence_spans[0].source_id
    assert output["_artifacts"][0]["source_ids"] == [source_id]


@pytest.mark.asyncio
async def test_runtime_handler_fails_closed_on_untyped_fact_output() -> None:
    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"facts": [{"id": "q_001"}]}

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"legacy": _handler},
        tool_defs=(
            ToolDef(
                name="legacy",
                input_schema={"type": "object", "properties": {}},
                handler=_handler,
            ),
        ),
        attribution_run=AttributionRun.open(run_id="run", session_id="session"),
    )

    output = (await handlers["legacy"]({}, call_id="call")).public_payload()

    assert output["error"] is True
    assert output["error_code"] == "tool_output_contract_invalid"
    assert output["error_stage"] == "evidence_validation"
    assert output["retryable"] is False


@pytest.mark.asyncio
async def test_same_call_identity_rejects_changed_evidence_on_retry() -> None:
    amount = "1.00"

    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "balance": {"amount": amount},
        }

    def _extract(_payload: dict[str, object]) -> list[EvidenceObservation]:
        return [
            EvidenceObservation(
                source="quant",
                kind="observation",
                label="Balance",
                display_value=f"HKD {_payload['balance']['amount']}",
                numeric_value=Decimal(str(_payload["balance"]["amount"])),
                unit="currency",
                currency="HKD",
                locator="balance.amount",
            )
        ]

    run = AttributionRun.open(run_id="run", session_id="session")
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"balance": _handler},
        tool_defs=(
            ToolDef(
                name="balance",
                input_schema={"type": "object", "properties": {}},
                handler=_handler,
                evidence=ToolEvidenceSpec(extractors=(_extract,)),
            ),
        ),
        attribution_run=run,
    )
    await handlers["balance"](
        {}, call_id="same-call", _singleflight=False  # type: ignore[call-arg]
    )
    amount = "2.00"

    output = (
        await handlers["balance"](
            {}, call_id="same-call", _singleflight=False  # type: ignore[call-arg]
        )
    ).public_payload()

    assert output["error"] is True
    assert output["error_stage"] == "evidence_materialization"
    assert run.evidence_count == 1
    assert run.freeze().evidence[0].source_revision.startswith("sha256:")


@pytest.mark.asyncio
async def test_runtime_tool_error_keeps_exception_detail_internal() -> None:
    from vestry.onboarding.errors import InvalidStageDraftError

    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        raise InvalidStageDraftError(
            "invalid",
            errors=[{"loc": ("field",), "msg": "bad", "type": "value_error"}],
        )

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"form_draft_review": _handler},
        tool_defs=(
            ToolDef(
                name="form_draft_review",
                input_schema={"type": "object", "properties": {}},
                handler=_handler,
            ),
        ),
        attribution_run=AttributionRun.open(run_id="run", session_id="session"),
    )
    outcome = await handlers["form_draft_review"]({}, call_id="call")
    output = outcome.public_payload()

    assert output["error"] is True
    assert "field" not in str(output)
    assert outcome.internal_error_type == "InvalidStageDraftError"
