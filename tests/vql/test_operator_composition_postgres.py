"""Composition through the production PostgreSQL graph and source closure."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine, extractor
from tests.vql.test_set_analysis_postgres import assert_proof as assert_source_proof
from vestry.agents.guardian.agent import GuardianAgent
from vestry.vql.catalog import Catalog


def assert_proof(bundle, name):
    answer = assert_source_proof(bundle, name)
    checked = GuardianAgent().validate(answer)
    assert checked.is_valid, [(issue.code, issue.message) for issue in checked.issues]
    return answer


@pytest.mark.parametrize("op", ["min", "max", "first", "last"])
@pytest.mark.parametrize("field", ["description", "date"])
@pytest.mark.parametrize("bounds", [(-1, 0), (None, 0), (1, 2)])
async def test_literal_window(op, field, bounds):
    from tests.vql.test_calendar_derivations import dated_engine

    service, _ = dated_engine()
    values = (
        [f"Meal {i}" for i in range(4)]
        if field == "description"
        else ["2025-10-31", "2026-10-01", "2026-10-15", None]
    )
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "order_by": [{"field": "amount"}],
                    "rows": bounds,
                    "functions": [
                        {"name": "label", "op": op, "field": field},
                        {"name": "n", "op": "count"},
                    ],
                }
            ],
        }
    )
    rows = scalar_datasets(result)["w"]["rows"]
    for i, row in enumerate(rows):
        start, end = bounds
        left = max(0, i + start) if start is not None else 0
        right = min(3, i + end) if end is not None else 3
        vals = values[left : right + 1]
        selected = [v for v in vals if v is not None] if op in {"min", "max"} else vals
        expected = (
            {
                "min": min,
                "max": max,
                "first": lambda xs: xs[0],
                "last": lambda xs: xs[-1],
            }[op](selected)
            if selected
            else None
        )
        assert row["label"] == expected, (i, op, row)
    answer = assert_proof(result, "w")
    # A valid-looking source graph must not authorize a corrupted literal value.
    formulas = [f for f in answer.attribution.formulas if f.kind == "literal_extremum"]
    if formulas:
        output_id = formulas[0].output_evidence_id
        graph = answer.attribution.model_copy(
            update={
                "evidence": tuple(
                    item.model_copy(
                        update={
                            "literal": item.literal.model_copy(
                                update={
                                    "lexical_value": "1900-01-01"
                                    if item.literal.datatype == "date"
                                    else "corrupted-extremum"
                                }
                            )
                        }
                    )
                    if item.evidence_id == output_id
                    else item
                    for item in answer.attribution.evidence
                )
            }
        )
        rejected = GuardianAgent().validate(
            answer.model_copy(update={"attribution": graph})
        )
        assert "FORMULA_RESULT_MISMATCH" in {issue.code for issue in rejected.issues}


@pytest.mark.parametrize("bounds", [(-2, 1), (2, 4), (-4, -2), (None, 0), (0, None)])
async def test_sparse_two_windows(bounds):
    service, _ = engine(n=15)
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "a",
                    "source": "t",
                    "order_by": [{"field": "amount"}],
                    "rows": [-1, 0],
                    "functions": [{"name": "running", "op": "sum", "field": "amount"}],
                },
                {
                    "name": "b",
                    "source": "a",
                    "order_by": [{"field": "amount"}],
                    "rows": bounds,
                    "functions": [
                        {"name": op, "op": op, "field": "running"}
                        for op in ["sum", "min", "max", "count"]
                    ],
                },
            ],
            "views": [
                {
                    "name": "out",
                    "source": "b",
                    "where": [
                        {"field": "amount", "op": "in", "value": ["2", "8", "14"]}
                    ],
                }
            ],
        }
    )
    rows = scalar_datasets(result)["out"]["rows"]
    running = [Decimal(1)] + [Decimal(i * 2 + 1) for i in range(1, 15)]
    for row in rows:
        i = int(row["amount"]) - 1
        left = max(0, i + bounds[0]) if bounds[0] is not None else 0
        right = min(14, i + bounds[1]) if bounds[1] is not None else 14
        vals = running[left : right + 1] if left <= right else []
        for op, value in [
            ("sum", sum(vals) if vals else None),
            ("min", min(vals) if vals else None),
            ("max", max(vals) if vals else None),
            ("count", len(vals)),
        ]:
            assert (Decimal(row[op]) if row[op] is not None else None) == value, (
                bounds,
                i,
                op,
                row,
            )
    assert_proof(result, "out")


@pytest.mark.parametrize("op", ["sum", "mean", "min", "max", "count"])
async def test_nullable_sparse_windows(op):
    service, _ = engine(n=9)
    relation = service.catalog.resolve("transaction")
    values = [None, "2", None, "4", None, None, "7", "8", None]

    async def read(p):
        data = await relation.execute(p)
        for r, v in zip(data["items"], values, strict=True):
            r["amount"] = v
        return data

    def extract(data):
        return [
            o.model_copy(update={"locator": f"items.{i}.amount"})
            for i, r in enumerate(data["items"])
            if r["amount"] is not None
            for o in extractor({"items": [r]})
        ]

    service.catalog = Catalog([replace(relation, execute=read, extractors=(extract,))])
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "order_by": [{"field": "transaction_id"}],
                    "rows": [-1, 1],
                    "functions": [{"name": "v", "op": op, "field": "amount"}],
                }
            ],
            "views": [
                {
                    "name": "out",
                    "source": "w",
                    "where": [
                        {
                            "field": "transaction_id",
                            "op": "in",
                            "value": ["t0", "t4", "t8"],
                        }
                    ],
                }
            ],
        }
    )
    for r in scalar_datasets(result)["out"]["rows"]:
        i = int(r["transaction_id"][1:])
        vs = [
            Decimal(v) for v in values[max(0, i - 1) : min(9, i + 2)] if v is not None
        ]
        e = (
            len(vs)
            if op == "count"
            else (
                None
                if not vs
                else {
                    "sum": sum(vs),
                    "mean": sum(vs) / len(vs),
                    "min": min(vs),
                    "max": max(vs),
                }[op]
            )
        )
        assert (Decimal(r["v"]) if r["v"] is not None else None) == e, (i, op, r)
    assert_proof(result, "out")


async def test_group_column_does_not_claim_the_last_currency():
    service, _ = engine(n=4, currencies=["USD", "HKD"])
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "g",
                    "source": "t",
                    "group_by": ["currency"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                }
            ],
        }
    )
    assert "currency" not in result["items"]["g"]["columns"]["total"]
    assert result["items"]["g"]["columns"]["total"]["unit"] == "currency"
    assert_proof(result, "g")


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("op", ["sum", "mean", "min", "max"])
async def test_grouped_coordinates_survive_conversion_and_reuse(native, op):
    from pydantic_core import to_jsonable_python
    from sqlalchemy import Numeric, String, column, select, values

    from tests.vql.test_quantity_derivations import quantities_engine
    from vestry.vql.contracts import Program
    from vestry.vql.native_plan import NativeSource

    service, _ = quantities_engine(per_unit=None)
    original = service.catalog.resolve("transaction")
    dataset = [
        {
            "transaction_id": f"t{i}",
            "amount": Decimal(amount),
            "currency": currency,
            "cadence": cadence,
        }
        for i, (amount, currency, cadence) in enumerate(
            [
                ("12", "USD", "month"),
                ("24", "HKD", "year"),
                ("36", "USD", "month"),
                ("48", "HKD", "year"),
            ]
        )
    ]
    captures = []

    def capture(rows):
        captures.extend(rows)
        return {"items": to_jsonable_python(rows), "query_scope": {"ledger_id": "L1"}}

    async def read(_parameters):
        if not native:
            return capture(dataset)
        t = values(
            column("transaction_id", String),
            column("amount", Numeric),
            column("currency", String),
            column("cadence", String),
            name="source_rows",
        ).data([tuple(r.values()) for r in dataset])
        return NativeSource(select(t), ("transaction_id",), capture)

    def extract(data):
        return [
            o.model_copy(update={"per_unit": data["items"][i]["cadence"]})
            for i, o in enumerate(original.extractors[0](data))
        ]

    shape = {
        "type": "quantity",
        "currency_field": "currency",
        "per_unit_field": "cadence",
        "per_unit_values": {"month": "month", "year": "year"},
    }
    service.catalog = Catalog(
        [
            replace(
                original,
                execute=read,
                extractors=(extract,),
                columns={
                    "transaction_id": {"type": "string"},
                    "amount": shape,
                    "currency": {"type": "string"},
                    "cadence": {"type": "string"},
                },
                default_columns=("amount",),
            ),
            service.catalog.resolve("financial", "fx"),
        ]
    )
    request = {
        "queries": [
            {"name": "t", "domain": "transaction"},
            {"name": "fx", "domain": "financial", "view": "fx"},
        ],
        "views": [
            {
                "name": "g",
                "source": "t",
                "group_by": ["currency", "cadence"],
                "aggregates": [{"name": "total", "op": op, "field": "amount"}],
            },
            {
                "name": "out",
                "source": "g",
                "derive": [
                    {
                        "name": "monthly",
                        "op": "expression",
                        "expression": "period_equivalent(total, 'month')",
                    },
                    {
                        "name": "hkd",
                        "op": "expression",
                        "expression": "convert_currency(monthly, 'HKD', fx)",
                    },
                ],
            },
        ],
        "outputs": ["g", "out"],
    }
    result = await service.execute(request)
    expected = {"sum": [48, 72], "mean": [24, 36], "min": [12, 24], "max": [36, 48]}[op]
    rows = scalar_datasets(result)["out"]["rows"]
    for row in rows:
        ix = 0 if row["currency"] == "USD" else 1
        value = Decimal(expected[ix])
        monthly = value if ix == 0 else value / 12
        assert Decimal(row["hkd"]) == monthly * (Decimal("7.846") if ix == 0 else 1)
    assert len(captures) == 4
    assert "currency" not in result["items"]["g"]["columns"]["total"]
    assert "per_unit" not in result["items"]["g"]["columns"]["total"]
    assert_proof(result, "out")
    reused = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [
                        {"name": "g", "result_id": result["items"]["g"]["result_id"]}
                    ],
                    "windows": [
                        {
                            "name": "w",
                            "source": "g",
                            "partition_by": ["currency", "cadence"],
                            "order_by": [{"field": "total"}],
                            "functions": [
                                {
                                    "name": "previous",
                                    "op": "lag",
                                    "field": "total",
                                    "offset": 0,
                                }
                            ],
                        }
                    ],
                }
            ),
            reused={"g": (result, "g")},
        )
    )
    assert len(captures) == 4
    assert_proof(reused, "w")
