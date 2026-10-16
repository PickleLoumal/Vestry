"""Finite result coverage and evidence quality through execution and replay."""

from decimal import Decimal
from unittest.mock import patch

import pytest

from tests.analysis_runtime.test_command_authoring import (
    _calculation_context,
    _execute_calculation,
)
from tests.analysis_runtime.test_command_authoring import (
    runtime as _native_runtime_fixture,
)
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.tool_evidence import observations_to_evidence
from vestry.attribution.validation import validate_attribution
from vestry.orchestrator.tools.analysis_workspace import (
    _analysis_evidence,
    _tool_output,
)
from vestry.runtime.loop.execution import _answer_with_validation_issues

native_runtime = _native_runtime_fixture


def compile_result(context, result):
    output = _tool_output(result, chat_session_id="chat", max_output_tokens=2000)
    # Mapping a receipt to evidence must not evaluate its formulas again.
    with patch(
        "vestry.analysis_runtime.contracts.evaluate_decimal_expression",
        side_effect=AssertionError("evidence projection repeated arithmetic"),
    ):
        observations = _analysis_evidence(output)
    handles = context.attribution_run.ingest_tool_result(
        call_id="publication",
        tool_name="analysis_exec",
        drafts=observations_to_evidence(observations, source_revision="publication"),
    )
    answer = AnswerAttributor.compile(
        raw_markdown="| Metric | Result |\n| --- | --- |\n"
        + "\n".join(
            f"| {value.key} | {value_anchor(handle.alias, handle.display_value)} |"
            for value, handle in zip(result.values, handles, strict=True)
        ),
        evidence=context.attribution_run.freeze(),
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    return _answer_with_validation_issues(answer, report.issues), report


@pytest.mark.asyncio
@pytest.mark.parametrize("supply_inputs", [False, True])
async def test_existing_share_survives_without_formula_and_keeps_quality(
    native_runtime, supply_inputs
):
    context = _calculation_context("20", "100")
    result = await _execute_calculation(
        native_runtime,
        context,
        [
            {"key": "share", "value": "20", "unit": "percent"},
            {"key": "double_share", "expression": "share * 2"},
        ],
        supply_inputs=supply_inputs,
    )
    assert result.status == "succeeded"
    assert [Decimal(v.value) for v in result.values] == [Decimal("20"), Decimal("40")]
    restored = native_runtime.store.terminal_result(
        result.workspace_id, result.execution_id
    )
    assert restored == result
    answer, report = compile_result(context, restored)
    assert any(issue.code == "OPAQUE_DERIVATION" for issue in report.issues)
    assert all(
        a.status == "unverifiable" and a.confidence == 0
        for a in answer.attribution.assessments
    )
    assert len(answer.attribution.evidence) >= 2


@pytest.mark.asyncio
async def test_all_category_shares_use_same_total_and_survive_receipt_replay(
    native_runtime,
):
    # Ten categories, including uncategorized: fixed total, explicit six-month period.
    amounts = [
        "38002.48",
        "34229.32",
        "28734.73",
        "21449.47",
        "19877.44",
        "16750.90",
        "16162.36",
        "11756.95",
        "4688.22",
        "3047.60",
    ]
    total = sum(map(Decimal, amounts))
    for amount in amounts:
        context = _calculation_context(
            amount,
            str(total),
            periods={"current": "2026-04/2026-09", "previous": "2026-04/2026-09"},
        )
        result = await _execute_calculation(
            native_runtime,
            context,
            [
                {"key": "share", "expression": "current / previous * 100"},
                {"key": "monthly", "expression": "current / 6"},
            ],
        )
        assert result.status == "succeeded" and not result.value_errors
        assert result.values[0].unit == "percent"
        assert abs(
            Decimal(result.values[0].value) - Decimal(amount) / total * 100
        ) < Decimal("1e-24")
        restored = native_runtime.store.terminal_result(
            result.workspace_id, result.execution_id
        )
        assert restored == result
        answer, report = compile_result(context, restored)
        assert report.is_valid, report.issues
        assert all(
            a.status == "verified_derived" for a in answer.attribution.assessments
        )
        assert all(v.temporal_scope == "2026-04/2026-09" for v in restored.values)


@pytest.mark.asyncio
async def test_source_arithmetic_owns_percent_and_monthly_units(native_runtime):
    context = _calculation_context("20", "100", per_unit="month")
    result = await _execute_calculation(
        native_runtime,
        context,
        [
            {"key": "share", "unit": "ratio", "expression": "current / previous * 100"},
            {"key": "net", "unit": "HKD/year", "expression": "current - previous"},
        ],
    )
    assert not result.value_errors
    assert result.values[0].unit == "percent"
    assert Decimal(result.values[0].value) == Decimal("20")
    assert result.values[1].currency == "HKD" and result.values[1].per_unit == "month"
    _, report = compile_result(context, result)
    assert report.is_valid, report.issues


@pytest.mark.asyncio
async def test_currency_conflict_is_visible_and_quality_propagates(native_runtime):
    context = _calculation_context("20", "100")
    result = await _execute_calculation(
        native_runtime,
        context,
        [
            {"key": "foreign", "kind": "simulation", "value": "10", "currency": "USD"},
            {"key": "mixed", "expression": "current + foreign"},
            {"key": "dependent", "expression": "mixed * 2"},
        ],
    )
    assert result.status == "succeeded" and result.value_errors
    assert [Decimal(v.value) for v in result.values] == [
        Decimal("10"),
        Decimal("30"),
        Decimal("60"),
    ]
    answer, report = compile_result(context, result)
    assert any(i.code == "FORMULA_QUANTITY_IDENTITY_MISMATCH" for i in report.issues)
    assert [a.status for a in answer.attribution.assessments][-2:] == [
        "unverifiable",
        "unverifiable",
    ]


@pytest.mark.asyncio
async def test_unresolved_formula_preserves_existing_number_but_not_invented_number(
    native_runtime,
):
    context = _calculation_context()
    result = await _execute_calculation(
        native_runtime,
        context,
        [
            {
                "key": "existing",
                "value": "20",
                "unit": "percent",
                "expression": "missing / previous * 100",
            },
            {"key": "undefined", "expression": "current / (previous - previous)"},
            {"key": "not_finite", "value": "NaN", "unit": "percent"},
        ],
    )
    assert result.status == "succeeded"
    assert [(v.key, v.value) for v in result.values] == [("existing", "20")]
    assert len(result.value_errors) == 3
    answer, report = compile_result(context, result)
    assert report.is_valid  # Coherent graph; quality is carried by its assessment.
    assert answer.attribution.assessments[0].status == "unverifiable"


@pytest.mark.asyncio
async def test_unused_input_keeps_calculated_value_and_is_assessed(native_runtime):
    context = _calculation_context("20", "100")
    result = await _execute_calculation(
        native_runtime,
        context,
        {
            "key": "share",
            "expression": "x0",
            "inputs": [{"name": "current"}, {"name": "previous"}],
        },
    )
    assert result.status == "succeeded"
    assert Decimal(result.values[0].value) == Decimal("20")
    answer, report = compile_result(context, result)
    assert any(i.code == "FORMULA_UNUSED_INPUT" for i in report.issues)
    assert answer.attribution.assessments[0].status == "unverifiable"
