from __future__ import annotations

import asyncio
import json
from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.application.services.vql import build_catalog
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    DecimalExpressionDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)
from vestry.attribution.financial_evidence import materialize_financial_observations
from vestry.attribution.run import (
    AttributionRun,
    DerivationResolutionError,
)
from vestry.attribution.scope import (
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
)
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.evidence import (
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
        raw_markdown="; ".join(
            f"Result {value_anchor(handle.alias, handle.display_value)}"
            for handle in handles
        ),
        evidence=snapshot,
    )
    return {issue.code for issue in GuardianAgent().validate(answer).issues}


def _decimal_derivation_for_handles(handles) -> DecimalExpressionDerivationDraft:
    return DecimalExpressionDerivationDraft(
        expression="x0-x1",
        inputs=tuple(
            EvidenceDerivationInput(evidence_id=handle.evidence_id)
            for handle in handles
        ),
    )


def test_document_observation_uses_canonical_source_contract() -> None:
    observation = EvidenceObservation(
        source="document",
        kind="observation",
        label="Imported fact",
        display_value="42",
        locator="value",
    )
    draft = observation_to_evidence(observation, source_revision="document-v1")
    assert draft.source == "document"
    with pytest.raises(ValueError):
        observation_to_evidence(
            observation, source_revision="document-v1", source_override="unknown"
        )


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
        derivation=DecimalExpressionDerivationDraft(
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
    months = by_locator["cash_flow_summary.month_count"]
    assert months.numeric_value == Decimal("3")
    assert months.unit == "month"
    assert months.aggregation == "count"
    assert months.metadata["is_partial"] is True
    for field in ("income_total", "expense_total", "net_total"):
        assert by_locator[f"cash_flow_summary.{field}"].metadata["is_partial"] is True
    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" not in _formula_issue_codes(
        observations,
        run_id="cash-flow-quantity-identity",
    )


def test_category_period_comparison_materializes_ranked_change_evidence() -> None:
    from vestry.application.services.financial_analysis import (
        _category_period_comparison,
    )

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
        "expense_breakdown.categories.dining.percentage"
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


def test_category_trailing_average_materializes_replayable_comparison_evidence() -> (
    None
):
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
                    "current_start_date": "2026-09-01",
                    "current_end_date": "2026-09-10",
                    "previous_start_date": "2026-08-01",
                    "previous_end_date": "2026-08-10",
                    "prev_total": "300",
                    "change_amount": "150",
                    "change_pct": "50",
                    "trailing_average": "240",
                    "change_from_trailing_average": "210",
                    "change_from_trailing_average_pct": "87.5",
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
    category_base = "expense_breakdown.comparison.categories.dining"
    assert by_locator[
        "expense_breakdown.comparison.trailing_average"
    ].numeric_value == Decimal("240")
    assert by_locator[
        "expense_breakdown.comparison.change_from_trailing_average"
    ].numeric_value == Decimal("210")
    assert by_locator[f"{category_base}.trailing_average"].numeric_value == Decimal(
        "130"
    )
    assert by_locator[
        f"{category_base}.change_from_trailing_average"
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


def test_tool_extraction_publishes_only_drafts_with_deterministic_revision() -> None:
    payload = {"balance": {"currency": "HKD", "net_worth": "123.40"}}

    spec = ToolEvidenceSpec(
        extractors=build_catalog(None).resolve("financial", "balance").extractors
    )
    first = materialize_tool_evidence("vql", payload, spec).payload
    second = materialize_tool_evidence("vql", payload, spec).payload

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


def test_source_resolution_is_shared_within_attachment_not_between_results(monkeypatch):
    from vestry.orchestrator import tool_evidence_runtime

    original = tool_evidence_runtime.resolve_source_locator
    calls = []

    def measured(payload, locator):
        calls.append((payload["amount"], locator))
        return original(payload, locator)

    monkeypatch.setattr(tool_evidence_runtime, "resolve_source_locator", measured)
    spec = ToolEvidenceSpec(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="ledger",
                    kind="observation",
                    label="Amount",
                    display_value="1 HKD",
                    numeric_value=Decimal("1"),
                    unit="currency",
                    currency="HKD",
                    locator="amount",
                )
            ],
        ),
    )
    matched = materialize_tool_evidence("vql", {"amount": "1"}, spec).payload
    changed = materialize_tool_evidence("vql", {"amount": "2"}, spec).payload
    assert calls == [("1", "amount"), ("2", "amount")]
    assert (
        matched["evidence"][0]["metadata"]["confidence_basis"] == "source_value_match"
    )
    assert "confidence_basis" not in changed["evidence"][0]["metadata"]
    assert len(changed["evidence"]) == 1


def test_ledger_reads_keep_ledger_as_the_direct_evidence_source() -> None:
    output = materialize_tool_evidence(
        "vql",
        {
            "accounts": [
                {
                    "name": "Operating",
                    "currency_code": "HKD",
                    "current_balance": "100.00",
                }
            ]
        },
        ToolEvidenceSpec(extractors=build_catalog(None).resolve("account").extractors),
    ).payload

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
        with pytest.raises(ValueError, match="does not resolve"):
            materialize_tool_evidence(
                "__missing_proof__",
                {"metrics": {}},
                evidence_registry._evidence_spec_for_tool("__missing_proof__"),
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
    output = materialize_tool_evidence("quant_scoped_read", payload, spec).payload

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

    output = materialize_tool_evidence(
        "quant_scoped_read",
        {
            "metrics": {
                "expense": "25.00",
                "total_expense": "100.00",
            }
        },
        spec,
    ).payload

    draft = EvidenceDraft.model_validate_json(
        json.dumps(output["evidence"][0], ensure_ascii=False)
    )
    assert draft.kind == "calculation"
    assert draft.locator == "metrics.expense_share"
    assert draft.derivation is not None


@pytest.mark.parametrize("entity_scope", [None, "category:fitness"])
def test_calculation_does_not_invent_ledger_subject(entity_scope) -> None:
    source_scope = {
        "ledger_id": "ledger-1",
        "entity_scope": "ledger:ledger-1",
        "start_date": "2026-07-01",
        "end_date": "2026-09-30",
    }
    observation = EvidenceObservation(
        source="calc",
        kind="derived",
        label="Category monthly average",
        display_value="1,138.00 HKD/month",
        numeric_value=Decimal("1138"),
        unit="currency",
        currency="HKD",
        per_unit="month",
        locator="monthly_average",
        measure="cash_flow_amount",
        entity_scope=entity_scope,
        temporal_scope="2026-07-01/2026-09-30",
        derivation={
            "expression": "x0 / x1",
            "inputs": ({"locator": "category_total"}, {"locator": "months"}),
        },
        metadata={
            "scope_payload": source_scope,
            "scope_fingerprint": scope_fingerprint(source_scope),
        },
    )
    result = observation_to_evidence(observation, source_revision="actual-read")
    assert result.quantity.entity_scope == entity_scope
    assert result.quantity.semantic_key.entity_id == entity_scope
    assert result.quantity.temporal_scope == "2026-07-01/2026-09-30"
    assert result.metadata["scope_payload"] == source_scope
    assert result.metadata["scope_fingerprint"] == scope_fingerprint(source_scope)
    assert result.derivation.expression == "x0 / x1"


@pytest.mark.parametrize("financial_adapter", [False, True])
def test_related_account_and_category_do_not_replace_the_measured_entity(
    financial_adapter,
):
    keys = []
    for entity in ("subscription:alpha", "subscription:beta"):
        source = {
            "source": "ledger",
            "kind": "metric",
            "label": "Recurring charge",
            "numeric_value": Decimal("120"),
            "display_value": "120.00 HKD",
            "unit": "currency",
            "currency": "HKD",
            "locator": "amount",
            "measure": "cash_flow_amount",
            "entity_scope": entity,
            "metadata": {"account_id": "shared-card", "category_id": "shared-category"},
        }
        observation = (
            materialize_financial_observations([source])[0]
            if financial_adapter
            else EvidenceObservation(**source)
        )
        item = observation_to_evidence(observation, source_revision="source")
        assert item.quantity.semantic_key.entity_id == entity
        keys.append(item.quantity.semantic_key)
    assert keys[0] != keys[1]


@pytest.mark.parametrize(
    "declared",
    [
        {"entity_scope": "installment:plan"},
        {"entity_id": "installment:plan"},
        {"metadata": {"entity_scope": "installment:plan"}},
        {"metadata": {"entity_id": "installment:plan"}},
        {"entity_scope": "installment:plan", "entity_id": "related-card"},
    ],
)
def test_quantity_subject_has_one_owner_across_public_identity_fields(declared):
    metadata = {
        "account_id": "related-card",
        "category_id": "related-category",
        "source_record_key": "storage-row",
        "scope_payload": {"ledger_id": "ledger-owner"},
        **declared.get("metadata", {}),
    }
    source = EvidenceObservation(
        source="ledger",
        kind="metric",
        label="Installment liability",
        display_value="100.00 HKD",
        numeric_value=Decimal(100),
        unit="currency",
        currency="HKD",
        locator="amount",
        measure="installment_liability",
        **{key: value for key, value in declared.items() if key != "metadata"},
        metadata=metadata,
    )
    evidence = observation_to_evidence(source, source_revision="current-read")
    assert evidence.quantity.entity_scope == "installment:plan"
    assert evidence.quantity.semantic_key.entity_id == "installment:plan"
    assert evidence.metadata["scope_payload"] == {"ledger_id": "ledger-owner"}
    assert evidence.metadata["account_id"] == "related-card"


def test_related_record_ids_do_not_invent_a_calculation_subject():
    source = EvidenceObservation(
        source="calc",
        kind="derived",
        label="Difference between two subscriptions",
        display_value="5.00 HKD",
        numeric_value=Decimal(5),
        unit="currency",
        currency="HKD",
        locator="difference",
        measure="cash_flow_amount",
        derivation={
            "expression": "x0 - x1",
            "inputs": ({"locator": "a"}, {"locator": "b"}),
        },
        metadata={
            "account_id": "shared-card",
            "category_id": "shared-category",
            "source_record_key": "storage-row",
            "scope_payload": {"ledger_id": "owner"},
        },
    )
    evidence = observation_to_evidence(source, source_revision="current-read")
    assert evidence.quantity.entity_scope is None
    assert evidence.quantity.semantic_key.entity_id is None


@pytest.mark.parametrize(
    "declaration",
    [
        {"temporal_scope": "2026-10-26"},
        {"period_id": "2026-10-26"},
        {"metadata": {"temporal_scope": "2026-10-26"}},
        {"metadata": {"period_id": "2026-10-26"}},
        {
            "temporal_scope": "2026-10-26",
            "period_id": "2026-08-01/2026-10-26",
        },
    ],
)
def test_quantity_period_uses_measured_input_not_enclosing_calculation_window(
    declaration,
):
    window = {
        "ledger_id": "ledger",
        "start_date": "2026-08-01",
        "end_date": "2026-10-26",
    }
    item = observation_to_evidence(
        EvidenceObservation(
            source="ledger",
            kind="metric",
            label="Closing liquid assets used in runway",
            numeric_value=Decimal("96761.72"),
            display_value="96,761.72 HKD",
            unit="currency",
            currency="HKD",
            measure="liquid_assets_amount",
            entity_scope="ledger:ledger",
            locator="runway.inputs.liquid_assets",
            **{key: value for key, value in declaration.items() if key != "metadata"},
            metadata={"scope_payload": window, **declaration.get("metadata", {})},
        ),
        source_revision="current-position",
    )
    assert item.quantity.temporal_scope == "2026-10-26"
    assert item.quantity.semantic_key.period_id == "2026-10-26"
    assert item.metadata["scope_payload"] == window
    assert item.quantity.decimal_value == Decimal("96761.72")


@pytest.mark.parametrize("kind", ["income", "expense"])
def test_category_amount_and_share_keep_the_producer_subject(kind):
    collection = "sources" if kind == "income" else "categories"
    payload = {
        "reporting_currency": "HKD",
        f"{kind}_breakdown": {
            "currency": "HKD",
            f"total_{kind}": "200",
            "period_start_date": "2026-01-01",
            "period_end_date": "2026-01-31",
            collection: [
                {
                    "name": "Shared leaf name",
                    "category_id": identity,
                    "path": f"{identity}/Shared leaf name",
                    "amount": "100",
                    "percentage": "50",
                }
                for identity in ("first", "second")
            ],
        },
    }
    observed = [
        observation_to_evidence(o, source_revision="current-read")
        for o in extract_quant_evidence(payload)
        if o.metadata.get("category_id") in {"first", "second"}
    ]
    assert len(observed) == 4
    for evidence in observed:
        subject = f"category:{evidence.metadata['category_id']}"
        assert evidence.quantity.entity_scope == subject
        assert evidence.quantity.semantic_key.entity_id == subject
    assert {e.quantity.entity_scope for e in observed} == {
        "category:first",
        "category:second",
    }


def test_attachment_owns_tool_identity_and_evidence() -> None:
    output = materialize_tool_evidence(
        "ledger_accounts_read",
        {"tool_name": "wrong_tool", "evidence": [{"forged": True}]},
        ToolEvidenceSpec(requires_evidence=False),
    ).payload

    assert output["tool_name"] == "ledger_accounts_read"
    assert output["evidence"] == []


def test_attachment_preserves_owned_scope_without_rehashing(monkeypatch) -> None:
    from vestry.orchestrator import tool_evidence_runtime

    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "as_of": "2026-07-24",
        }
    )
    fingerprint = scope["scope_fingerprint"]
    scope_payload = {
        key: value for key, value in scope.items() if key != "scope_fingerprint"
    }

    def unexpected_hash(_scope):
        pytest.fail("Evidence attachment rehashed an already owned scope")

    monkeypatch.setattr(tool_evidence_runtime, "scope_fingerprint", unexpected_hash)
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
                    metadata={
                        "scope_payload": scope_payload,
                        "scope_fingerprint": fingerprint,
                    },
                )
            ],
        ),
    )
    result = materialize_tool_evidence(
        "scoped_read",
        {
            "query_scope": scope,
            "scope_payload": scope_payload,
            "scope_fingerprint": fingerprint,
            "balance": "1.00",
        },
        spec,
    )
    assert len(result.drafts) == 1
    assert result.drafts[0].metadata["scope_payload"] == scope_payload
    assert result.drafts[0].metadata["scope_fingerprint"] == fingerprint
    assert result.drafts[0].quantity.decimal_value == Decimal("1.00")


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
        materialize_tool_evidence("ledger_transactions_query", {"items": []}, spec)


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

    async def _capture_snapshot(snapshot):
        from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult

        snapshots.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    source_snapshot_tasks = {}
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
        source_snapshot_tasks=source_snapshot_tasks,
        snapshot_user_id="user-1",
        snapshot_ledger_id="ledger-1",
    )

    first = (
        await handlers["ledger_accounts_read"](
            {},
            call_id="call-7",
            _singleflight=False,  # type: ignore[call-arg]
        )
    ).public_payload()
    retry = (
        await handlers["ledger_accounts_read"](
            {},
            call_id="call-7",
            _singleflight=False,  # type: ignore[call-arg]
        )
    ).public_payload()
    other_call = (
        await handlers["ledger_accounts_read"](
            {},
            call_id="call-8",
            _singleflight=False,  # type: ignore[call-arg]
        )
    ).public_payload()
    await asyncio.gather(*source_snapshot_tasks.values())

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
    assert "source_content_hash" not in run.freeze().evidence[0].metadata
    assert len(run.freeze().sources[0].content_hash) == 64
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
                    "schema_version": 2,
                    "artifact_id": "artifact-1",
                    "kind": "json",
                    "name": "result.json",
                    "mime": "application/json",
                    "sha256": (
                        "1633902c6cbba5e7770dbed172df754a25078bb76efe1f23474edc87f1a47655"
                    ),
                    "byte_length": 11,
                    "content": {"kind": "inline", "data": {"rows": []}},
                    "source_ids": [],
                    "evidence_ids": [],
                    "derivation_ids": [],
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
        {},
        call_id="same-call",
        _singleflight=False,  # type: ignore[call-arg]
    )
    amount = "2.00"

    output = (
        await handlers["balance"](
            {},
            call_id="same-call",
            _singleflight=False,  # type: ignore[call-arg]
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
        custom_tool_handlers={"onboarding_stage_review": _handler},
        tool_defs=(
            ToolDef(
                name="onboarding_stage_review",
                input_schema={"type": "object", "properties": {}},
                handler=_handler,
            ),
        ),
        attribution_run=AttributionRun.open(run_id="run", session_id="session"),
    )
    outcome = await handlers["onboarding_stage_review"]({}, call_id="call")
    output = outcome.public_payload()

    assert output["error"] is True
    assert "field" not in str(output)
    assert outcome.internal_error_type == "InvalidStageDraftError"


@pytest.mark.parametrize(
    "raw, supplied, expected", [(42, None, 1.0), (41, None, None), (42, 0.6, 0.6)]
)
def test_source_value_confidence_requires_an_exact_match(raw, supplied, expected):
    output = materialize_tool_evidence(
        "ledger_value",
        {"amount": raw},
        ToolEvidenceSpec(
            extractors=(
                lambda _: [
                    EvidenceObservation(
                        source="ledger",
                        kind="metric",
                        label="Amount",
                        display_value="42 HKD",
                        numeric_value=Decimal("42"),
                        currency="HKD",
                        unit="currency",
                        locator="amount",
                        confidence=supplied,
                    )
                ],
            )
        ),
    ).payload
    evidence = output["evidence"][0]
    assert evidence["confidence"] == expected
    assert (evidence["metadata"].get("confidence_basis") == "source_value_match") == (
        raw == 42 and supplied is None
    )


@pytest.mark.parametrize(
    "source_amount, declared_share, expression, expected",
    [
        (1800, "7.2", "x0/x1*100", 1.0),
        (1801, "7.2", "x0/x1*100", None),
        (1800, "8", "x0/x1*100", None),
        (1800, "7.2", "7.2", None),
    ],
)
def test_derived_confidence_checks_source_operands_without_a_duplicate_result_field(
    source_amount,
    declared_share,
    expression,
    expected,
):
    from vestry.attribution.tool_evidence import (
        VerifiableDerivationObservation,
    )

    observations = [
        EvidenceObservation(
            source="ledger",
            kind="metric",
            label=key,
            display_value=f"{value} HKD",
            numeric_value=Decimal(value),
            unit="currency",
            currency="HKD",
            locator=key,
        )
        for key, value in (("category_amount", "1800"), ("total_amount", "25000"))
    ]
    observations.append(
        EvidenceObservation(
            source="calc",
            kind="derived",
            label="Allocation share",
            display_value=f"{declared_share}%",
            numeric_value=Decimal(declared_share),
            unit="percent",
            locator="calculated_share",
            derivation=VerifiableDerivationObservation(
                expression=expression,
                inputs=(
                    EvidenceDerivationInput(locator="category_amount"),
                    EvidenceDerivationInput(locator="total_amount"),
                ),
            ),
        )
    )
    output = materialize_tool_evidence(
        "budget_get_plan",
        {"category_amount": source_amount, "total_amount": 25000},
        ToolEvidenceSpec(extractors=(lambda _: observations,)),
    ).payload
    derived = output["evidence"][-1]
    assert derived["confidence"] == expected
    assert derived["metadata"].get("confidence_basis") == (
        "source_calculation_match" if expected else None
    )
    assert "calculated_share" not in output
