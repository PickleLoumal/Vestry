"""VQL identifiers belong to VQL, not the Python expression implementation."""

import keyword
from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.formula_semantics import evaluate_decimal_expression
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.vql.contracts import Program
from vestry.vql.metric_expression import Operand, RelationCall, bind_expression


@pytest.mark.parametrize("padding", [" ", "\t", "\n  "])
@pytest.mark.parametrize(
    ("expression", "source"),
    [
        ("-pmt(r_mid/12, horizon, -bal.net_worth, target_nw)", None),
        ("(\n收入 + quantity(1, 'month')\n)", None),
        ("class.raise + 0.12345678901234567890123456789", None),
        ("amount * quantity(12, 'month')", ""),
    ],
)
def test_outer_whitespace_preserves_expression_and_dependencies(
    padding, expression, source
):
    expected = bind_expression(expression, source=source)
    actual = bind_expression(padding + expression + padding, source=source)
    assert actual == expected


@pytest.mark.parametrize("name", keyword.kwlist)
def test_all_public_identifiers_bind_as_scalars_and_fields(name):
    scalar = bind_expression(f"{name} + {name}")
    assert list(scalar.operands.values()) == [Operand(name, "value")]
    assert scalar.expression.replace(" ", "") == "x0+x0"
    field = bind_expression(f"records.{name}")
    assert list(field.operands.values()) == [Operand("records", name)]
    row = bind_expression(f"{name} + 1", source="")
    assert list(row.operands.values()) == [Operand("", name)]


def test_nested_calls_keep_named_dependencies_and_exact_literals():
    bound = bind_expression(
        "sum(class.raise * 0.12345678901234567890123456789) + raise"
    )
    reduction, scalar = bound.operands.values()
    assert isinstance(reduction, RelationCall)
    assert reduction.operation == "sum"
    assert list(reduction.argument.operands.values()) == [Operand("class", "raise")]
    assert "0.12345678901234567890123456789" in reduction.argument.expression
    assert scalar == Operand("raise", "value")


def test_identifier_encoding_does_not_capture_existing_names_or_unit_literals():
    bound = bind_expression("raise + __vql_identifier_0 + 收入 + quantity(1, 'month')")
    assert list(bound.operands.values()) == [
        Operand("raise", "value"),
        Operand("__vql_identifier_0", "value"),
        Operand("收入", "value"),
    ]
    assert "'month'" in bound.expression
    converted = bind_expression("period_equivalent(raise, 'month')")
    assert converted.references == (Operand("raise", "value"),)


@pytest.mark.parametrize(("name", "ascii_name"), [("\uff21", "A"), ("\u212a", "K")])
@pytest.mark.parametrize("source", [None, ""])
@pytest.mark.parametrize("prefix", ["", "rows."])
def test_unicode_identifier_spelling_preserves_distinct_values(
    name, ascii_name, source, prefix
):
    values = {prefix + name: Decimal(2), prefix + ascii_name: Decimal(7)}
    bound = bind_expression(" + ".join(values), source=source)
    inputs = tuple(
        values[
            operand.field
            if source is not None
            else operand.source
            if not prefix
            else f"{operand.source}.{operand.field}"
        ]
        for operand in bound.operands.values()
    )
    result, used, _ = evaluate_decimal_expression(bound.expression, inputs)
    assert result == Decimal(9)
    assert used == {0, 1}


def test_unicode_names_survive_nested_conversion_and_alias_collisions():
    bound = bind_expression(
        "sum(convert_currency(\uff43\uff4c\uff41\uff53\uff53."
        "\uff52\uff41\uff49\uff53\uff45, 'HKD', \uff46\uff52\uff4f\uff4d))"
        " + __vql_identifier_0 + class.raise"
    )
    assert bound.references == (
        Operand("\uff43\uff4c\uff41\uff53\uff53", "\uff52\uff41\uff49\uff53\uff45"),
        Operand("__vql_identifier_0", "value"),
        Operand("class", "raise"),
    )
    assert bound.rate_relations == ("\uff46\uff52\uff4f\uff4d",)


@pytest.mark.parametrize("expression", ["\uff21 * 2", "\uff21 + A"])
def test_planner_preserves_unicode_metric_dependencies(expression):
    service, calls = engine()
    prepared = service.prepare(
        Program.model_validate(
            {
                "metrics": [
                    {"name": "\uff21", "expression": "2"},
                    {"name": "A", "expression": "7"},
                    {"name": "result", "expression": expression},
                ],
                "outputs": ["result"],
            }
        )
    )
    metric = next(op for op in prepared.plan.operators if op.name == "result")
    expected = (Operand("\uff21", "value"),)
    if expression == "\uff21 + A":
        expected += (Operand("A", "value"),)
    assert metric.bound.references == expected
    assert calls == []


@pytest.mark.asyncio
async def test_salary_raise_executes_in_postgres_with_complete_source_dependencies():
    runtime = NativeRuntime(engine()[0])
    result = await runtime.query(
        {
            "inputs": [
                {
                    "name": name,
                    "kind": "assumption",
                    "value": value,
                    "unit": "HKD/month",
                    "label": name,
                    "scenario_id": "salary",
                }
                for name, value in (
                    ("net", "-2649.03"),
                    ("cut", "6061"),
                    ("raise", "8000"),
                )
            ],
            "metrics": [{"name": "growth_net", "expression": "net + cut + raise"}],
            "outputs": ["growth_net"],
        }
    )
    item = returned_item(result, "growth_net")
    assert Decimal(item["rows"][0]["value"]["value"]) == Decimal("11411.97")
    checked = verify_answer_snapshot(
        AnswerAttributor.compile_results(
            references=(item["ref"],), evidence=runtime.run.freeze()
        ),
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked
