"""Compound scenarios keep inputs, time units and arithmetic in the SQL graph."""

from decimal import Decimal, localcontext

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from tests.vql.test_native_sources_postgres import replay
from vestry.attribution.formula_semantics import (
    SCALAR_QUANTITY_SIGNATURE,
    evaluate_decimal_expression,
    infer_formula_quantity_signature,
)
from vestry.vql.observation_storage import observation_records


def assumption(name, value, unit="scalar"):
    return {
        "name": name,
        "kind": "assumption",
        "value": value,
        "unit": unit,
        "label": name,
        "scenario_id": "growth_scenario",
    }


@pytest.mark.parametrize(
    "expression, expected",
    [
        ("1 / 4", ".25"),
        ("exp(0)", "1"),
        ("0", "0"),
        ("round(12.345, 2)", "12.34"),
        ("round(13.5)", "14"),
        ("round(12.345, 38)", "12.345"),
    ],
)
@pytest.mark.asyncio
async def test_closed_expression_has_its_own_proof_and_composes_with_source(
    expression, expected
):
    from tests.support.vql_publication import returned_item
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.validation import validate_attribution

    query_engine, calls = engine()
    native = NativeRuntime(query_engine)
    scale_result = await native.query(
        {"metrics": [{"name": "scale", "expression": expression}]}
    )
    scale = returned_item(scale_result, "scale")
    field = scale["rows"][0]["value"]
    evidence = native.run.reference_index().evidence_for_reference(field["ref"])
    assert evidence.quantity.decimal_value == Decimal(expected)
    assert evidence.source == "calc"
    assert calls == []
    formula = next(
        f
        for f in native.run.freeze().formulas
        if f.output_evidence_id == evidence.evidence_id
    )
    assert formula.input_evidence_ids == ()
    assert formula.expression == expression

    result = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "reuse": [{"name": "scale", "result_id": scale["result_id"]}],
            "metrics": [{"name": "portion", "expression": "sum(tx.amount) * scale"}],
            "outputs": ["portion"],
        }
    )
    portion = returned_item(result, "portion")["rows"][0]["value"]
    answer = AnswerAttributor.compile(
        raw_markdown=field["answer_token"] + " " + portion["answer_token"],
        evidence=native.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()
    amount = native.run.reference_index().evidence_for_reference(portion["ref"])
    assert amount.quantity.decimal_value == Decimal(expected) * 10
    assert amount.quantity.canonical_unit == "HKD"
    assert len(calls) == 1

    changed = evidence.model_copy(
        update={
            "quantity": evidence.quantity.model_copy(
                update={"decimal_value": Decimal("99")}
            )
        }
    )
    report = validate_attribution(
        document=answer.document,
        attribution=answer.attribution.model_copy(
            update={
                "evidence": tuple(
                    changed if e.evidence_id == evidence.evidence_id else e
                    for e in answer.attribution.evidence
                )
            }
        ),
    )
    assert "FORMULA_RESULT_MISMATCH" in {issue.code for issue in report.issues}


@pytest.mark.parametrize("places", ["1+1", "-1", "39", "digits", "2.0"])
@pytest.mark.asyncio
async def test_invalid_round_places_rejected_before_sql_and_by_replay(
    places, monkeypatch
):
    from vestry.vql.native_plan import NativePlan

    async def unexpected_execution(*_args, **_kwargs):
        pytest.fail("Invalid decimal places reached PostgreSQL")

    monkeypatch.setattr(NativePlan, "execute", unexpected_execution)
    native = NativeRuntime(engine()[0])
    with pytest.raises(ValueError, match="round decimal places"):
        await native.query(
            {
                "inputs": [assumption("digits", "2")],
                "metrics": [
                    {"name": "rounded", "expression": f"round(12.345, {places})"}
                ],
            }
        )
    replay_places = "x0" if places == "digits" else places
    with pytest.raises(ValueError, match="round decimal places"):
        evaluate_decimal_expression(
            f"round(12.345, {replay_places})", (Decimal(2),), precision=38
        )


def test_invalid_expression_identifies_its_named_metric():
    from vestry.vql.contracts import Metric

    with pytest.raises(
        ValueError, match=r"Metric 'growth' .*valid arithmetic expression"
    ):
        _ = Metric(name="growth", expression="exp(1 +").bound


@pytest.mark.asyncio
async def test_independent_type_errors_are_reported_together_before_sql(monkeypatch):
    from vestry.vql.native_plan import NativePlan

    async def unexpected_execution(*_args, **_kwargs):
        pytest.fail("An invalid financial plan must not execute a partial SQL graph")

    monkeypatch.setattr(NativePlan, "execute", unexpected_execution)
    native = NativeRuntime(engine()[0])
    with pytest.raises(ValueError) as error:
        await native.query(
            {
                "inputs": [
                    assumption("rate", ".04"),
                    assumption("term", "50", "month"),
                    assumption("balance", "1000", "HKD"),
                    assumption("payment", "100", "HKD/month"),
                    assumption("annual_payment", "1200", "HKD/year"),
                ],
                "metrics": [
                    {"name": "growth", "expression": "(1 + rate) ** term"},
                    {"name": "stock_plus_rate", "expression": "balance + payment"},
                    {"name": "mixed_cadence", "expression": "payment + annual_payment"},
                    {"name": "future", "expression": "balance * growth"},
                ],
            }
        )
    messages = str(error.value).splitlines()
    assert len(messages) == 4
    assert messages[0] == "VQL compilation errors:"
    assert [message.split(":", 1)[0] for message in messages[1:]] == [
        "growth",
        "stock_plus_rate",
        "mixed_cadence",
    ]
    assert "dimensionless" in messages[1]
    assert "HKD" in messages[2]
    assert "month" in messages[3] and "year" in messages[3]
    assert native.proofs == []
    assert native.bundles == []


@pytest.mark.parametrize(
    "expression",
    [
        "percent_to_ratio(x0) / 12",
        "percent_to_ratio(x0 / 12)",
        "percent_to_ratio(x0 * (1 / 12))",
    ],
)
def test_explicit_percentage_conversion_has_one_scale_and_identity(expression):
    percent = ("percentage", "percent", None, None, None)
    assert infer_formula_quantity_signature(expression, (percent,)) == (
        "ratio",
        "ratio",
        None,
        None,
        None,
    )
    value, used, _ = evaluate_decimal_expression(expression, (Decimal("3"),))
    assert value == Decimal(".0025")
    assert used == {0}


def test_scale_conversion_preserves_cadence_and_round_trips():
    source = ("percentage", "percent", None, "year", None)
    assert infer_formula_quantity_signature("percent_to_ratio(x0)", (source,)) == (
        "ratio",
        "ratio",
        None,
        "year",
        None,
    )
    expression = "ratio_to_percent(percent_to_ratio(x0))"
    assert infer_formula_quantity_signature(expression, (source,)) == source
    assert evaluate_decimal_expression(expression, (Decimal("3"),))[0] == 3


@pytest.mark.asyncio
async def test_native_percentage_compounding_retains_annual_assumption_and_proof():
    from tests.support.vql_publication import returned_item
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    native = NativeRuntime(engine()[0])
    program = {
        "inputs": [
            assumption("annual", "3", "percent"),
            assumption("term", "50", "month"),
            assumption("cadence", "1", "month"),
            assumption("balance", "140260.04", "HKD"),
            assumption("target", "1000000", "HKD"),
        ],
        "metrics": [
            {"name": "rate", "expression": "percent_to_ratio(annual) / 12"},
            {"name": "growth", "expression": "(1 + rate) ** (term / cadence)"},
            {"name": "annuity", "expression": "(growth - 1) / rate * cadence"},
            {"name": "required", "expression": "(target - balance * growth) / annuity"},
            {"name": "annual_again", "expression": "ratio_to_percent(rate * 12)"},
        ],
        "outputs": ["annual", "annual_again", "required"],
    }
    result = await native.query(program)
    cell = returned_item(result, "required")["rows"][0]["value"]
    evidence = native.run.reference_index().evidence_for_reference(cell["ref"])
    assert evidence.quantity.per_unit == "month"
    assert evidence.quantity.currency == "HKD"
    assert evidence.quantity.decimal_value.quantize(Decimal(".01")) == Decimal(
        "15813.31"
    )
    for name in ("annual", "annual_again"):
        rate_cell = returned_item(result, name)["rows"][0]["value"]
        rate = native.run.reference_index().evidence_for_reference(rate_cell["ref"])
        assert rate.quantity.canonical_unit == "percent"
        assert rate.quantity.decimal_value == 3
        assert rate.quantity.scenario_id == "growth_scenario"
    answer = AnswerAttributor.compile(
        raw_markdown=cell["answer_token"], evidence=native.run.freeze()
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()


@pytest.mark.parametrize("expression", ["x0", "x0 * 1", "x0 ** 1", "x0 ** x1"])
def test_ratio_power_preserves_the_dimensionless_ratio_kind(expression):
    ratio = ("ratio", "ratio", None, None, None)
    assert (
        infer_formula_quantity_signature(expression, (ratio, SCALAR_QUANTITY_SIGNATURE))
        == ratio
    )


@pytest.mark.asyncio
async def test_compounded_currency_ratio_keeps_percentage_through_native_publication():
    from tests.support.vql_publication import returned_item
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    native = NativeRuntime(engine()[0])
    result = await native.query(
        {
            "inputs": [
                assumption("current", "140260.04", "HKD"),
                assumption("target", "1000000", "HKD"),
                assumption("periods", "50", "scalar"),
            ],
            "metrics": [
                {"name": "multiple", "expression": "target / current"},
                {"name": "annual_factor", "expression": "multiple ** (12 / periods)"},
                {"name": "annual_growth", "expression": "(annual_factor - 1) * 100"},
            ],
            "outputs": ["annual_growth"],
        }
    )
    cell = returned_item(result, "annual_growth")["rows"][0]["value"]
    evidence = native.run.reference_index().evidence_for_reference(cell["ref"])
    assert evidence.quantity.canonical_unit == "percent"
    assert evidence.quantity.decimal_value.quantize(Decimal(".01")) == Decimal("60.23")
    assert "60.23%" in cell["answer_token"]
    assert evidence.quantity.scenario_id == "growth_scenario"
    answer = AnswerAttributor.compile(
        raw_markdown=cell["answer_token"], evidence=native.run.freeze()
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()


@pytest.mark.asyncio
async def test_monthly_contribution_is_computed_from_rate_and_duration_in_sql():
    service, reads = engine()
    runtime = NativeRuntime(service)
    await runtime.query(
        {
            "inputs": [
                assumption("balance", "140247.81", "HKD"),
                assumption("target", "1000000", "HKD"),
                assumption("rate", ".04"),
                assumption("term", "50", "month"),
                assumption("cadence", "1", "month"),
            ],
            "metrics": [
                {
                    "name": "growth",
                    "expression": (
                        "(1 + rate.value / 12) ** (term.value / cadence.value)"
                    ),
                },
                {
                    "name": "annuity_time",
                    "expression": (
                        "(growth.value - 1) / (rate.value / 12) * cadence.value"
                    ),
                },
                {
                    "name": "required",
                    "expression": (
                        "round((target.value - balance.value * growth.value) "
                        "/ annuity_time.value, 2)"
                    ),
                },
            ],
            "outputs": ["growth", "annuity_time", "required"],
        }
    )
    bundle = runtime.bundles[-1]
    rows = scalar_datasets(bundle)
    with localcontext() as context:
        context.prec = 38
        monthly_rate = Decimal(".04") / 12
        growth = (1 + monthly_rate) ** 50
        expected = (
            (Decimal("1000000") - Decimal("140247.81") * growth)
            / ((growth - 1) / monthly_rate)
        ).quantize(Decimal(".01"))
    assert (
        Decimal(rows["required"]["rows"][0]["value"]) == expected == Decimal("15362.99")
    )
    assert rows["required"]["columns"]["value"]["per_unit"] == "month"
    assert rows["annuity_time"]["columns"]["value"]["unit"] == "month"
    assert not reads
    replay(bundle)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("base", "exponent"),
    [
        ("1.04", "50"),
        ("1.0025", "-360"),
        ("1.04", ".5"),
        ("1", "0"),
        ("1.0033333333333333333333333333333333333", "98"),
        ("-2", "3"),
    ],
)
async def test_power_preserves_decimal_value_and_proof(base, exponent):
    service, _ = engine()
    runtime = NativeRuntime(service)
    await runtime.query(
        {
            "inputs": [assumption("base", base), assumption("power", exponent)],
            "metrics": [{"name": "result", "expression": "base.value ** power.value"}],
        }
    )
    bundle = runtime.bundles[-1]
    expected, used, _ = evaluate_decimal_expression(
        "x0 ** x1", (Decimal(base), Decimal(exponent)), precision=38
    )
    assert used == {0, 1}
    assert Decimal(scalar_datasets(bundle)["result"]["rows"][0]["value"]) == expected
    replay(bundle)


@pytest.mark.asyncio
async def test_compounding_period_count_retains_native_calculation_and_sources():
    native = NativeRuntime(engine()[0])
    await native.query(
        {
            "inputs": [
                assumption("balance", "140247.81", "HKD"),
                assumption("rate", ".05", "ratio"),
                assumption("periods", "50", "count"),
            ],
            "metrics": [
                {
                    "name": "grown",
                    "expression": "balance.value * (1 + rate.value/12)**periods.value",
                }
            ],
        }
    )
    bundle = native.bundles[-1]
    expected, _, _ = evaluate_decimal_expression(
        "x0 * (1 + x1/12)**x2",
        (Decimal("140247.81"), Decimal(".05"), Decimal("50")),
        precision=38,
    )
    assert Decimal(scalar_datasets(bundle)["grown"]["rows"][0]["value"]) == expected
    replay(bundle)


@pytest.mark.asyncio
async def test_unrounded_annuity_retains_the_full_precision_power_proof():
    service, _ = engine()
    runtime = NativeRuntime(service)
    await runtime.query(
        {
            "inputs": [
                assumption("target", "1000000", "HKD"),
                assumption("balance", "84777.8", "HKD"),
                assumption("rate", ".04"),
                assumption("periods", "98"),
            ],
            "metrics": [
                {
                    "name": "required",
                    "expression": (
                        "(target.value-balance.value*(1+rate.value/12)**periods.value)"
                        "*(rate.value/12)/((1+rate.value/12)**periods.value-1)"
                    ),
                }
            ],
        }
    )
    bundle = runtime.bundles[-1]
    assert Decimal(scalar_datasets(bundle)["required"]["rows"][0]["value"]) == (
        Decimal("7629.3586498559548793539690816288309498")
    )
    replay(bundle)


def test_power_uses_dimensionless_exponent_not_an_unconverted_duration():
    assert (
        infer_formula_quantity_signature(
            "x0 ** (x1 / x2)",
            (
                SCALAR_QUANTITY_SIGNATURE,
                ("duration", "month", None, None, None),
                ("duration", "month", None, None, None),
            ),
        )
        == SCALAR_QUANTITY_SIGNATURE
    )
    with pytest.raises(ValueError, match="dimensionless"):
        infer_formula_quantity_signature(
            "x0 ** x1",
            (SCALAR_QUANTITY_SIGNATURE, ("duration", "month", None, None, None)),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("expression", "value"),
    [
        ("ln(base)", "1.0041666666666666666666666666666666667"),
        ("ln(base)", ".0001"),
        ("ln(base)", "1"),
        ("exp(base)", "1"),
        ("exp(base)", "-1"),
        ("exp(base)", "0"),
    ],
)
async def test_transcendental_metric_preserves_decimal_value_and_sources(
    expression, value
):
    native = NativeRuntime(engine()[0])
    await native.query(
        {
            "inputs": [assumption("base", value)],
            "metrics": [{"name": "result", "expression": expression}],
        }
    )
    bundle = native.bundles[-1]
    expected, used, _ = evaluate_decimal_expression(
        expression.replace("base", "x0"), (Decimal(value),), precision=38
    )
    assert used == {0}
    assert Decimal(scalar_datasets(bundle)["result"]["rows"][0]["value"]) == expected
    replay(bundle)


@pytest.mark.asyncio
async def test_goal_duration_uses_native_logarithms_and_retains_all_scenario_inputs():
    native = NativeRuntime(engine()[0])
    await native.query(
        {
            "inputs": [
                assumption("balance", "38330.02", "HKD"),
                assumption("target", "1000000", "HKD"),
                assumption("contribution", "11606.26", "HKD/month"),
                assumption("cadence", "1", "month"),
                assumption("rate", ".05"),
            ],
            "metrics": [
                {"name": "r", "expression": "rate/12"},
                {
                    "name": "duration",
                    "expression": (
                        "ln((target + contribution*cadence/r) / "
                        "(balance + contribution*cadence/r)) / ln(1+r) * cadence"
                    ),
                },
            ],
            "outputs": ["duration"],
        }
    )
    bundle = native.bundles[-1]
    duration = scalar_datasets(bundle)["duration"]
    assert duration["columns"]["value"]["unit"] == "month"
    with localcontext() as context:
        context.prec = 38
        rate = Decimal(".05") / 12
        contribution = Decimal("11606.26")
        expected = (
            (1000000 + contribution / rate)
            / (Decimal("38330.02") + contribution / rate)
        ).ln() / (1 + rate).ln()
    assert Decimal(duration["rows"][0]["value"]) == expected
    locator = bundle["items"]["duration"]["rows"][0]["cells"]["value"]
    observation = next(
        o for o in observation_records(bundle) if o["locator"] == locator
    )
    assert observation["scenario_id"] == "growth_scenario"
    assert observation["kind"] == "simulation"
    snapshot = native.run.freeze()
    assert {
        e.label
        for e in snapshot.evidence
        if e.quantity and e.quantity.semantic_role == "formula_constant"
    } == {"balance", "target", "contribution", "cadence", "rate"}
    replay(bundle)


@pytest.mark.parametrize("function", ["ln", "exp"])
@pytest.mark.parametrize(
    "signature",
    [
        ("currency", "HKD", "HKD", None, None),
        ("duration", "month", None, None, None),
        ("percentage", "percent", None, None, None),
        ("rate", "bps", None, None, None),
        ("rate", "rate", None, "month", None),
    ],
)
def test_transcendental_requires_dimensionless_input(function, signature):
    with pytest.raises(ValueError, match="dimensionless"):
        infer_formula_quantity_signature(f"{function}(x0)", (signature,))


def test_log_accepts_ratios_formed_from_equal_currency_units():
    money = ("currency", "HKD", "HKD", None, None)
    assert infer_formula_quantity_signature("ln(x0/x1)", (money, money)) == (
        SCALAR_QUANTITY_SIGNATURE
    )


@pytest.mark.parametrize("expression", ["ln(1+x0)", "exp(x0)", "(1+x0)**2"])
def test_fractional_rate_and_ratio_use_the_same_dimensionless_arithmetic(expression):
    rate = ("rate", "rate", None, None, None)
    ratio = ("ratio", "ratio", None, None, None)
    assert infer_formula_quantity_signature(expression, (rate,)) == (
        infer_formula_quantity_signature(expression, (ratio,))
    )


@pytest.mark.parametrize("conversion", ["x1 / 100", "x1 * 0.01", "x1 / (50 + 50)"])
def test_percentage_conversion_is_consumed_once_in_a_denominator(conversion):
    ratio = ("ratio", "ratio", None, None, None)
    percent = ("percentage", "percent", None, None, None)
    normalized = f"x0 / ({conversion})"
    assert infer_formula_quantity_signature(normalized, (ratio, percent)) == ratio
    assert (
        infer_formula_quantity_signature(f"({normalized}) * 100", (ratio, percent))
        == percent
    )


@pytest.mark.asyncio
async def test_annuity_inline_staged_and_reused_share_value_units_and_sources():
    from tests.support.vql_publication import returned_item
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    native = NativeRuntime(engine()[0])
    factor = "((1 + rate / 100) ** periods - 1) / (rate / 100)"
    first = await native.query(
        {
            "inputs": [
                assumption("rate", "5", "percent"),
                assumption("periods", "4", "scalar"),
                assumption("payment", "12000", "HKD"),
            ],
            "metrics": [
                {"name": "factor", "expression": factor},
                {"name": "inline", "expression": f"payment * ({factor})"},
                {"name": "staged", "expression": "payment * factor"},
            ],
            "outputs": ["factor", "payment", "inline", "staged"],
        }
    )
    factor_item = returned_item(first, "factor")
    payment_item = returned_item(first, "payment")
    second = await native.query(
        {
            "reuse": [
                {"name": "saved_factor", "result_id": factor_item["result_id"]},
                {"name": "saved_payment", "result_id": payment_item["result_id"]},
            ],
            "metrics": [
                {
                    "name": "reused",
                    "expression": "saved_factor.value * saved_payment.value",
                }
            ],
            "outputs": ["reused"],
        }
    )
    cells = [
        returned_item(first, name)["rows"][0]["value"] for name in ("inline", "staged")
    ]
    cells.append(returned_item(second, "reused")["rows"][0]["value"])
    for cell in cells:
        evidence = native.run.reference_index().evidence_for_reference(cell["ref"])
        assert evidence.quantity.decimal_value == Decimal("51721.50")
        assert evidence.quantity.canonical_unit == "HKD"
        assert evidence.quantity.scenario_id == "growth_scenario"
    factor_cell = factor_item["rows"][0]["value"]
    quantity = (
        native.run.reference_index().evidence_for_reference(factor_cell["ref"]).quantity
    )
    assert quantity.canonical_unit == "ratio"
    assert quantity.decimal_value == Decimal("4.310125")
    answer = AnswerAttributor.compile(
        raw_markdown="; ".join(cell["answer_token"] for cell in cells),
        evidence=native.run.freeze(),
    )
    verified = verify_answer_snapshot(
        answer,
        interaction_id=native.run.run_id,
        source_snapshots=tuple(native.proofs),
    )
    assert verified.status == "passed", verified.model_dump_json()
