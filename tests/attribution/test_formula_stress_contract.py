"""Regression cases from the September stress run, with synthetic amounts."""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from tests.attribution.test_formula_subscription_contract import _runtime_tool_def
from vestry.agents.quant.engine_evidence import (
    extract_formula_evidence,
    extract_fx_rate_evidence,
)
from vestry.agents.quant.tools import quant_eval_formula_impl
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_payload_with_fingerprint,
)
from vestry.orchestrator.tools.model_projection import project_formula_for_model


def stress_inputs():
    """Exact source semantics from the failing run, using non-private values."""
    extra, quantities, scopes = {}, {}, {}
    definitions = {
        "income": ("30000", "HKD", "month", "cash_flow_amount", "six_months"),
        "expense": ("34000", "HKD", "month", "cash_flow_amount", "six_months"),
        "inc_jul": ("29000", "HKD", None, "cash_flow_amount", "three_months"),
        "inc_jun": ("31000", "HKD", None, "cash_flow_amount", "three_months"),
        "exp_jul": ("27000", "HKD", None, "cash_flow_amount", "three_months"),
        "exp_jun": ("33000", "HKD", None, "cash_flow_amount", "three_months"),
        "rent": ("5400", "HKD", None, "average_charge", "three_months"),
        "rent_total": ("32400", "HKD", None, "cash_flow_amount", "three_months"),
        "subs": ("800", "HKD", "month", "cash_flow_amount", "subscriptions"),
        "subs_usd": ("20", "USD", "month", "cash_flow_amount", "subscriptions"),
        "fx": ("7.8", "HKD", "USD", "fx_rate", None),
        "budget": ("35000", "HKD", None, "cash_flow_amount", "budget"),
        "drop": ("20", "percent", None, None, None),
    }
    for i, (name, (value, unit, per_unit, measure, period)) in enumerate(
        definitions.items()
    ):
        extra[name] = {"value": value, "evidence_alias": f"e_{i + 1:020d}"}
        quantities[name] = {
            "decimal_value": Decimal(value),
            "dimension": "percentage" if name == "drop" else "currency",
            "canonical_unit": unit,
            "currency": None if name == "drop" else unit,
            "per_unit": per_unit,
            "measure": measure,
            "semantic_role": "conversion_factor" if name == "fx" else "observation",
        }
        scopes[name] = {
            "source_authority": "user_current_turn"
            if name == "drop"
            else "live_system_of_record"
        }
        if period:
            scope = scope_payload_with_fingerprint(
                {
                    "ledger_id": "fixture",
                    "entity_scope": "ledger:fixture",
                    "period": period,
                }
            )
            scopes[name].update(
                scope_payload=canonical_scope_payload(scope),
                scope_fingerprint=scope["scope_fingerprint"],
            )
    extra.update(
        pct100={
            "value": 100,
            "provenance": "unit_conversion",
            "conversion": "ratio_to_percentage",
        },
        month={
            "value": 1,
            "dimension": "month",
            "provenance": "analysis_horizon",
            "start_date": "2026-09-01",
            "end_date": "2026-09-30",
            "month_count": "complete_calendar_months",
        },
        months_3={
            "value": 3,
            "dimension": "month",
            "provenance": "analysis_horizon",
            "start_date": "2026-06-01",
            "end_date": "2026-08-31",
            "month_count": "complete_calendar_months",
        },
    )
    return extra, quantities, scopes


SUBS = "(subs + subs_usd * fx)"
FAILED_ROWS = [
    {
        "label": "subscription_share_of_budget",
        "formula": f"{SUBS}/budget*pct100",
        "unit": "percentage",
    },
    {
        "label": "fixed_spend_before_installments",
        "formula": f"rent+{SUBS}",
        "unit": "currency",
        "currency": "HKD",
        "per_unit": "month",
    },
    {
        "label": "stressed_net_vs_july",
        "formula": "exp_jul-(inc_jul-inc_jul*drop/pct100)",
        "unit": "currency",
        "currency": "HKD",
        "per_unit": "month",
    },
    {
        "label": "stressed_net_vs_june",
        "formula": "exp_jun-(inc_jul-inc_jul*drop/pct100)",
        "unit": "currency",
        "currency": "HKD",
        "per_unit": "month",
    },
    {
        "label": "budget_cap_over_stressed_income",
        "formula": "budget-(income-income*drop/pct100)",
        "unit": "currency",
        "currency": "HKD",
        "per_unit": "month",
    },
]
CORRECTED_ROWS = deepcopy(FAILED_ROWS)
CORRECTED_ROWS[0]["formula"] = f"{SUBS}/(budget/month)*pct100"
CORRECTED_ROWS[1].update(
    label="observed_rent_monthly_average_plus_subscriptions",
    formula=f"rent_total/months_3+{SUBS}",
)
# These are period totals; do not falsely declare them as rates. June uses June income.
for row in CORRECTED_ROWS[2:4]:
    row.pop("per_unit")
CORRECTED_ROWS[3]["formula"] = "exp_jun-(inc_jun-inc_jun*drop/pct100)"
CORRECTED_ROWS[4]["formula"] = "budget/month-(income-income*drop/pct100)"
for row in FAILED_ROWS + CORRECTED_ROWS:
    row["scope_relation"] = "comparison"


async def evaluate(rows, *, inputs=None):
    extra, quantities, scopes = inputs or stress_inputs()
    return await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=rows,
        extra_context=extra,
        _quantity_context=quantities,
        _scope_context=scopes,
    )


@pytest.mark.asyncio
async def test_rejects_original_five_rows_and_calculates_corrected_semantics():
    failed = await evaluate(FAILED_ROWS)
    assert failed["failure_count"] == 5
    assert (
        failed["retryable"] is True
    )  # Invalid expressions must not quarantine the calculator.
    output = await evaluate(CORRECTED_ROWS)
    assert output["success_count"] == 5, output
    assert [
        Decimal(row["computed"]).quantize(Decimal(".01")) for row in output["results"]
    ] == [Decimal(x) for x in ("2.73", "11756.00", "3800.00", "8200.00", "11000.00")]
    assert all(
        row["derived_scope"]["ledger_id"] == "fixture" for row in output["results"]
    )
    assert output["results"][1]["measure"] == "cash_flow_amount"
    observations = extract_formula_evidence(output)
    assert (
        next(x for x in observations if x.locator == "results.1.computed").measure
        == "cash_flow_amount"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutation", ["missing_scope", "cross_ledger", "tampered_scope", "unknown_fx_source"]
)
async def test_fixed_formulas_still_reject_invalid_scope(mutation):
    inputs = stress_inputs()
    _extra, quantities, scopes = inputs
    if mutation == "missing_scope":
        scopes["subs"] = {"source_authority": "current_run_derivation"}
    elif mutation == "cross_ledger":
        s = scope_payload_with_fingerprint(
            {"ledger_id": "other", "entity_scope": "ledger:other"}
        )
        scopes["subs"].update(
            scope_payload=canonical_scope_payload(s),
            scope_fingerprint=s["scope_fingerprint"],
        )
    elif mutation == "tampered_scope":
        scopes["subs"]["scope_fingerprint"] = "0" * 64
    else:
        quantities["fx"]["semantic_role"] = "observation"
    result = (await evaluate(CORRECTED_ROWS[:1], inputs=inputs))["results"][0]
    assert result["ok"] is False
    assert result["error_code"] == "formula_scope_mismatch"


@pytest.mark.asyncio
async def test_percentage_scale_does_not_silently_multiply_income_by_twenty():
    row = {
        "formula": "income*drop",
        "unit": "currency",
        "currency": "HKD",
        "per_unit": "month",
        "scope_relation": "comparison",
    }
    failed = await evaluate([row])
    assert failed["results"][0]["ok"] is False
    assert "percentage scale" in failed["results"][0]["error"]
    row["formula"] = "income*drop/pct100"
    fixed = await evaluate([row])
    assert fixed["results"][0]["computed"] == "6000"


@pytest.mark.asyncio
async def test_projection_preserves_actionable_result_identity():
    output = await evaluate(FAILED_ROWS[2:3])
    projected = project_formula_for_model(output)
    error = projected["errors"][0]
    assert error["actual_identity"]["result"]["per_unit"] is None
    assert error["expected_identity"]["per_unit"] == "month"
    assert error["available_corrections"] == [
        "align_declared_output_with_the_expression_quantity_identity"
    ]
    assert projected["retryable"] is True


def test_calendar_schema_matches_exclusive_provenance_forms():
    schema = _runtime_tool_def("quant_eval_formula").render_tool()["parameters"]
    validator = Draft202012Validator(schema)
    month = stress_inputs()[0]["months_3"]
    payload = {
        "formulas": [{"formula": "x/months_3"}],
        "extra_context": {"months_3": month},
    }
    assert list(validator.iter_errors(payload)) == []
    guessed = deepcopy(payload)
    guessed["formulas"][0]["expected"] = 999999
    assert list(validator.iter_errors(guessed))
    for key, value in [
        ("day_count", None),
        ("day_count", "inclusive"),
        ("conversion", "months_per_year"),
    ]:
        invalid = deepcopy(payload)
        invalid["extra_context"]["months_3"][key] = value
        assert list(validator.iter_errors(invalid))


def test_fx_producer_declares_only_directional_quotes_as_conversion_factors():
    rates = extract_fx_rate_evidence({"rates": {"USD_HKD": 7.8, "unknown": 2}})
    assert rates[0].semantic_role == "conversion_factor"
    assert rates[1].semantic_role == "observation"


@pytest.mark.asyncio
async def test_failed_formula_batch_does_not_quarantine_corrected_calls():
    from tests.orchestrator.test_tool_scheduler import _buffered_call
    from vestry.orchestrator.tool_policy import PermissionDecision
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tool_scheduler import SchedulerToolResult, ToolSchedulerV2

    async def handler(arguments, *, call_id):
        import json

        assert call_id
        return json.loads(
            json.dumps(await evaluate(arguments["formulas"]), default=str)
        )

    state = ToolRuntimeState()
    scheduler = ToolSchedulerV2(tool_runtime_state=state)
    outcomes = []
    for i, formulas in enumerate((FAILED_ROWS, CORRECTED_ROWS)):
        result = await scheduler.execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id=f"formula-{i}",
                    tool_name="quant_eval_formula",
                    handler=handler,
                    arguments={"formulas": formulas},
                    permission=PermissionDecision.allow(),
                ),
            ),
            session_id="stress-formula-repair",
        )
        outcomes.append(
            next(x for x in result.events if isinstance(x, SchedulerToolResult))
        )
    assert state.nonretryable_failure_for("quant_eval_formula") is None
    assert outcomes[0].output["failure_count"] == 5
    assert outcomes[1].outcome.handler_executed is True
    assert outcomes[1].output["success_count"] == 5
