from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_quantity_derivations import quantities_engine
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.vql.contracts import Program
from vestry.vql.metric_expression import bind_expression
from vestry.vql.observation_storage import observation_records


def test_row_fields_have_one_namespace_including_nested_and_unicode_names():
    bound = bind_expression("收入 - right.expense + 收入", source="")
    assert bound.expression == "x0 - x1 + x0"
    assert [operand.field for operand in bound.operands.values()] == [
        "收入",
        "right.expense",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize(
    ("expression", "value", "currency"),
    [("1", "1", None), ("quantity(2, 'HKD')", "2", "HKD")],
)
async def test_constant_column_has_no_invented_operand_and_survives_reduction(
    native, expression, value, currency
):
    from tests.vql.test_column_reductions import native_engine
    from tests.vql.test_domain_protocol import engine

    service, _ = await native_engine(n=3) if native else engine(n=3)
    runtime = NativeRuntime(service)
    publication = await runtime.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "constants",
                    "source": "tx",
                    "where": [{"field": "transaction_id", "op": "ne", "value": "t0"}],
                    "derive": [
                        {
                            "name": "constant",
                            "op": "expression",
                            "expression": expression,
                        }
                    ],
                    "columns": ["transaction_id", "constant"],
                }
            ],
            "metrics": [{"name": "total", "expression": "sum(constants.constant)"}],
            "outputs": ["constants", "total"],
        }
    )
    rows = returned_item(publication, "constants")["rows"]
    assert len(rows) == 2
    index = runtime.run.reference_index()
    for row in rows:
        cell = row["constant"]
        assert Decimal(cell["value"]) == Decimal(value)
        evidence = index.evidence_for_reference(cell["ref"])
        assert evidence.quantity.semantic_role == "formula_constant"
        assert evidence.quantity.currency == currency
    bundle = runtime.bundles[-1]
    observations = {item["locator"]: item for item in observation_records(bundle)}
    for row in bundle["items"]["constants"]["rows"]:
        observation = observations[row["cells"]["constant"]]
        assert not observation["derivation"]["inputs"]
        assert observation["metadata"]["member_key"] == row["key"]
    assert Decimal(
        returned_item(publication, "total")["rows"][0]["value"]["value"]
    ) == 2 * Decimal(value)
    assert_proof(bundle, "constants")
    assert_proof(bundle, "total")


@pytest.mark.asyncio
async def test_projected_expression_retains_fact_owned_currencies_through_reuse():
    from tests.vql.test_domain_protocol import engine
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    service, _ = engine(n=3, currencies=["HKD", "USD"])
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "scaled",
                    "source": "tx",
                    "derive": [
                        {"name": "twice", "op": "expression", "expression": "amount*2"}
                    ],
                    "columns": ["transaction_id", "twice"],
                }
            ],
            "outputs": ["scaled"],
        }
    )
    scaled = returned_item(result, "scaled")
    assert set(scaled["columns"]) == {"transaction_id", "twice"}
    reused = await runtime.query(
        {
            "reuse": [{"name": "saved", "result_id": scaled["result_id"]}],
            "views": [
                {
                    "name": "restored",
                    "source": "saved",
                    "derive": [
                        {"name": "amount", "op": "expression", "expression": "twice/2"}
                    ],
                    "columns": ["transaction_id", "amount"],
                }
            ],
            "outputs": ["restored"],
        }
    )
    index = runtime.run.reference_index()
    for item, field, factor in (
        (scaled, "twice", 2),
        (returned_item(reused, "restored"), "amount", 1),
    ):
        for row in item["rows"]:
            i = int(row["transaction_id"]["value"][1:])
            cell = row[field]
            assert Decimal(cell["value"]) == Decimal((i + 1) * factor)
            assert index.evidence_for_reference(cell["ref"]).quantity.currency == (
                "USD" if i % 2 else "HKD"
            )
    checked = verify_answer_snapshot(
        AnswerAttributor.compile_results(
            references=(scaled["ref"], returned_item(reused, "restored")["ref"]),
            evidence=runtime.run.freeze(),
        ),
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert checked.status == "passed", checked


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("expression", "matched"),
    [
        ("left.amount - right.amount", "0"),
        ("min(left.amount, right.amount)", "1"),
        ("abs(right.amount)", "1"),
        ("round(right.amount, 0)", "1"),
    ],
)
async def test_outer_join_expressions_preserve_missing_sources(expression, matched):
    from tests.vql.test_domain_protocol import engine

    service, _ = engine(n=3)
    runtime = NativeRuntime(service)
    publication = await runtime.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "matched",
                    "source": "tx",
                    "where": [{"field": "transaction_id", "op": "eq", "value": "t0"}],
                },
                {
                    "name": "difference",
                    "source": "joined",
                    "derive": [
                        {"name": "delta", "op": "expression", "expression": expression},
                        {
                            "name": "twice",
                            "op": "expression",
                            "expression": "delta * 2",
                        },
                    ],
                },
                {
                    "name": "absent",
                    "source": "difference",
                    "where": [
                        {"field": "left.transaction_id", "op": "eq", "value": "t1"}
                    ],
                },
            ],
            "joins": [
                {
                    "name": "joined",
                    "left": "tx",
                    "right": "matched",
                    "on": {"transaction_id": "transaction_id"},
                    "cardinality": "one_to_one",
                    "how": "left",
                }
            ],
            "metrics": [
                {"name": "total", "expression": "sum(difference.delta)"},
                {"name": "missing", "expression": "absent.delta * 2"},
            ],
            "outputs": ["difference", "total", "missing"],
        }
    )
    rows = returned_item(publication, "difference")["rows"]
    assert len(rows) == 3
    for row in rows:
        if row["left.transaction_id"]["value"] == "t0":
            assert Decimal(row["delta"]["value"]) == Decimal(matched)
            assert row["delta"]["ref"]
        else:
            for name in ("right.amount", "delta", "twice"):
                assert row[name] == {"ref": None, "value": None, "datatype": "missing"}
    assert Decimal(
        returned_item(publication, "total")["rows"][0]["value"]["value"]
    ) == Decimal(matched)
    assert returned_item(publication, "missing")["rows"][0]["value"] == {
        "ref": None,
        "value": None,
        "datatype": "missing",
    }
    assert_proof(runtime.bundles[-1], "difference")
    assert_proof(runtime.bundles[-1], "total")


@pytest.mark.asyncio
async def test_public_row_arithmetic_composes_with_fx_aggregation_and_reuse():
    engine, calls = quantities_engine()
    runtime = NativeRuntime(engine)
    publication = await runtime.query(
        {
            "queries": [
                {"name": "tx", "domain": "transaction"},
                {"name": "fx", "domain": "financial", "view": "fx"},
            ],
            "views": [
                {
                    "name": "rows",
                    "source": "tx",
                    "derive": [
                        {
                            "name": "hkd",
                            "op": "expression",
                            "expression": "convert_currency(amount, 'HKD', fx)",
                        },
                        {"name": "half", "op": "expression", "expression": "hkd / 2"},
                        {
                            "name": "share",
                            "op": "expression",
                            "expression": "half / hkd",
                        },
                    ],
                    "columns": ["transaction_id", "hkd", "half", "share"],
                }
            ],
            "metrics": [{"name": "total", "expression": "sum(rows.half)"}],
            "outputs": ["rows", "total"],
        }
    )
    index = runtime.run.reference_index()
    rows = returned_item(publication, "rows")["rows"]
    assert len(rows) == 5
    for row in rows:
        assert Decimal(row["half"]["value"]) == Decimal(row["hkd"]["value"]) / 2
        share = index.evidence_for_reference(row["share"]["ref"])
        assert share.quantity.decimal_value == Decimal("0.5")
        assert share.quantity.dimension == "ratio"
    assert len(calls) == 1
    assert_proof(runtime.bundles[-1], "rows")
    assert_proof(runtime.bundles[-1], "total")
    reused = await runtime.query(
        {
            "reuse": [
                {
                    "name": "previous",
                    "result_id": returned_item(publication, "rows")["result_id"],
                }
            ],
            "views": [
                {
                    "name": "restored",
                    "source": "previous",
                    "derive": [
                        {"name": "whole", "op": "expression", "expression": "half * 2"},
                    ],
                }
            ],
        }
    )
    for original, row in zip(
        rows, returned_item(reused, "restored")["rows"], strict=True
    ):
        assert Decimal(original["hkd"]["value"]) == Decimal(row["whole"]["value"])
        assert row["half"]["ref"] == original["half"]["ref"]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_public_row_expression_uses_explicit_joined_fields():
    engine, _ = quantities_engine()
    bundle = await engine.execute(
        Program.model_validate(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "joins": [
                    {
                        "name": "joined",
                        "left": "tx",
                        "right": "tx",
                        "on": {"transaction_id": "transaction_id"},
                        "cardinality": "one_to_one",
                        "how": "inner",
                    }
                ],
                "views": [
                    {
                        "name": "difference",
                        "source": "joined",
                        "derive": [
                            {
                                "name": "delta",
                                "op": "expression",
                                "expression": "left.amount - right.amount",
                            }
                        ],
                    }
                ],
            }
        )
    )
    assert all(
        Decimal(row["delta"]) == 0
        for row in scalar_datasets(bundle)["difference"]["rows"]
    )
    assert_proof(bundle, "difference")


@pytest.mark.asyncio
async def test_row_expression_keeps_currency_mismatch_visible():
    engine, _ = quantities_engine()
    with pytest.raises(ValueError, match=r"(?i)currency|currenc|incompatible"):
        await engine.execute(
            {
                "queries": [
                    {"name": "tx", "domain": "transaction"},
                    {"name": "fx", "domain": "financial", "view": "fx"},
                ],
                "views": [
                    {
                        "name": "invalid",
                        "source": "tx",
                        "derive": [
                            {
                                "name": "hkd",
                                "op": "expression",
                                "expression": "convert_currency(amount, 'HKD', fx)",
                            },
                            {
                                "name": "mixed",
                                "op": "expression",
                                "expression": "amount + hkd",
                            },
                        ],
                    }
                ],
            }
        )
