"""Undefined financial results retain the calculation, not a fabricated number."""

import asyncio
from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime, returned_item
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.formula_semantics import evaluate_decimal_expression
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine


@pytest.mark.asyncio
async def test_sdk_decodes_undefined_duration_with_its_owned_type(monkeypatch):
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.vql.sdk import ledger_client

    runtime = NativeRuntime(
        DomainQueryEngine(Catalog([]), session_scope=relational_session)
    )
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    try:
        result = await asyncio.to_thread(
            ledger_client.query,
            {
                "inputs": inputs(".01", "1000", "-10000", "100000"),
                "metrics": [
                    {
                        "name": "duration",
                        "expression": "nper(rate,payment,present,future)",
                    }
                ],
                "outputs": ["duration"],
            },
        )
        value = ledger_client.scalar(result["items"]["duration"], "value")
        assert value.value is None
        assert value.unit == "month"
        assert value.datatype == "null"
        assert (
            value.ref
            == returned_item(runtime.publications[0], "duration")["rows"][0]["value"][
                "ref"
            ]
        )
    finally:
        await bridge.close()


def inputs(rate, payment, present, future):
    return [
        {
            "name": name,
            "kind": "assumption",
            "value": str(value),
            "unit": unit,
            "label": name,
            "scenario_id": "cash_schedule",
        }
        for name, value, unit in zip(
            ("rate", "payment", "present", "future"),
            (rate, payment, present, future),
            ("ratio", "HKD/month", "HKD", "HKD"),
            strict=True,
        )
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        ("0.0041666666666666666667", "3987.86", "-85032.53", "1000000"),
        ("0.01", "-1", "10000", "0"),
        ("0", "0", "-10000", "1000000"),
        ("0", "0", "-10000", "10000"),
        ("-1", "-100", "-10000", "1000000"),
        ("-1.1", "-100", "-10000", "1000000"),
    ],
)
async def test_nper_undefined_keeps_other_metrics_and_all_operand_sources(arguments):
    runtime = NativeRuntime(
        DomainQueryEngine(Catalog([]), session_scope=relational_session)
    )
    result = await runtime.query(
        {
            "inputs": inputs(*arguments),
            "metrics": [
                {
                    "name": "duration",
                    "expression": "nper(rate,payment,present,future)",
                },
                {"name": "gap", "expression": "future + present"},
                {
                    "name": "nested",
                    "expression": (
                        "abs(nper(rate,payment,present,future)) + quantity(1,'month')"
                    ),
                },
            ],
            "outputs": ["duration", "gap", "nested"],
        }
    )
    duration = returned_item(result, "duration")
    nested = returned_item(result, "nested")
    for item in (duration, nested):
        cell = item["rows"][0]["value"]
        assert cell["value"] is None
        assert cell["datatype"] == "null"
        assert cell["ref"]
        assert item["columns"]["value"]["unit"] == "month"
    gap = returned_item(result, "gap")["rows"][0]["value"]
    assert Decimal(gap["value"]) == Decimal(arguments[2]) + Decimal(arguments[3])
    formulas = runtime.run.freeze().formulas
    assert len(formulas) == 3
    assert len(formulas[0].input_evidence_ids) == 4
    answer = AnswerAttributor.compile_results(
        references=tuple(
            returned_item(result, name)["ref"] for name in ("duration", "gap", "nested")
        ),
        evidence=runtime.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked
    if arguments == ("0.0041666666666666666667", "3987.86", "-85032.53", "1000000"):
        from tests.attribution.test_validation import _replace_graph
        from vestry.agents.guardian import GuardianAgent

        # Changing the signed payment makes the equation solvable. Its old
        # NULL result must fail the same formula proof, not silently pass.
        formulas = list(answer.attribution.formulas)
        formulas[0] = formulas[0].model_copy(
            update={"expression": "nper(x0,-x1,x2,x3)"}
        )
        changed = _replace_graph(answer, formulas=tuple(formulas))
        report = GuardianAgent().validate(changed)
        assert any(issue.code == "FORMULA_RESULT_MISMATCH" for issue in report.issues)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments", [(".01", "0", "-10000", "100000"), ("0", "-1000", "-10000", "100000")]
)
async def test_nper_growth_without_payments_and_linear_case_are_still_finite(arguments):
    runtime = NativeRuntime(
        DomainQueryEngine(Catalog([]), session_scope=relational_session)
    )
    result = await runtime.query(
        {
            "inputs": inputs(*arguments),
            "metrics": [
                {"name": "duration", "expression": "nper(rate,payment,present,future)"}
            ],
            "outputs": ["duration"],
        }
    )
    actual = Decimal(returned_item(result, "duration")["rows"][0]["value"]["value"])
    expected = (
        Decimal(10).ln() / Decimal("1.01").ln() if arguments[0] != "0" else Decimal(90)
    )
    assert abs(actual - expected) < Decimal("1e-20")


def test_nested_undefined_expression_retains_all_inputs():
    arguments = tuple(map(Decimal, (".01", "1000", "-10000", "100000")))
    result, used, _ = evaluate_decimal_expression(
        "round(abs(nper(x0,x1,x2,x3)),2) * 2", arguments, precision=38
    )
    assert result is None
    assert used == {0, 1, 2, 3}


@pytest.mark.asyncio
async def test_undefined_column_keeps_complete_two_thousand_row_population():
    from tests.vql.test_domain_protocol import engine

    runtime = NativeRuntime(engine(n=2000)[0])
    item = returned_item(
        await runtime.query(
            {
                "queries": [{"name": "entries", "domain": "transaction"}],
                "views": [
                    {
                        "name": "periods",
                        "source": "entries",
                        "derive": [
                            {
                                "name": "duration",
                                "op": "expression",
                                "expression": (
                                    "nper(.01, amount/quantity(1,'month'), "
                                    "-quantity(10000,'HKD'), quantity(100000,'HKD'))"
                                ),
                            }
                        ],
                        "columns": ["transaction_id", "amount", "duration"],
                    }
                ],
                "outputs": ["periods"],
            }
        ),
        "periods",
    )
    assert len(item["rows"]) == 2000
    assert len({row["duration"]["ref"] for row in item["rows"]}) == 2000
    assert sum(row["duration"]["value"] is None for row in item["rows"]) == 901
    assert Decimal(item["rows"][0]["duration"]["value"]) > 0
    assert Decimal(item["rows"][-1]["duration"]["value"]) < 0
    answer = AnswerAttributor.compile_results(
        references=(item["ref"],), evidence=runtime.run.freeze()
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked


@pytest.mark.asyncio
async def test_undefined_fact_reference_keeps_numeric_type_and_same_source():
    runtime = NativeRuntime(
        DomainQueryEngine(Catalog([]), session_scope=relational_session)
    )
    first = returned_item(
        await runtime.query(
            {
                "inputs": inputs(".01", "1000", "-10000", "100000"),
                "metrics": [
                    {
                        "name": "duration",
                        "expression": "nper(rate,payment,present,future)",
                    }
                ],
                "outputs": ["duration"],
            }
        ),
        "duration",
    )
    reference = first["rows"][0]["value"]["ref"]
    second = await runtime.query(
        {
            "inputs": [{"name": "periods", "kind": "reference", "ref": reference}],
            "metrics": [
                {"name": "later", "expression": "periods + quantity(1,'month')"}
            ],
            "outputs": ["later", "periods"],
        }
    )
    for name in ("periods", "later"):
        item = returned_item(second, name)
        assert item["rows"][0]["value"]["ref"] == reference
        assert item["columns"]["value"]["unit"] == "month"
    answer = AnswerAttributor.compile_results(
        references=(returned_item(second, "later")["ref"],),
        evidence=runtime.run.freeze(),
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked
