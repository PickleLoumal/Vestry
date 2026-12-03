"""Public set/window plans through the production PostgreSQL graph and proofs."""

from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine, materialize
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.vql.observation_storage import observation_records


def assert_proof(bundle, name):
    snapshot, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"][name]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert checked.status == "passed", [
        (e.evidence_id, e.reason_codes)
        for e in checked.evidence
        if e.status != "passed"
    ]
    return answer


@pytest.mark.parametrize(
    "distinct,expected", [(False, [1, 2, 2, 3, 4]), (True, [1, 2, 3, 4])]
)
async def test_public_union_preserves_bag_and_set_semantics(distinct, expected):
    service, calls = engine()
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "a",
                    "source": "t",
                    "columns": ["amount", "currency"],
                    "where": [{"field": "amount", "op": "lte", "value": "2"}],
                },
                {
                    "name": "b",
                    "source": "t",
                    "columns": ["amount", "currency"],
                    "where": [{"field": "amount", "op": "gte", "value": "2"}],
                },
                {
                    "name": "out",
                    "source": "combined",
                    "order_by": [{"field": "amount"}],
                },
            ],
            "unions": [
                {"name": "combined", "sources": ["a", "b"], "distinct": distinct}
            ],
        }
    )
    rows = scalar_datasets(result)["out"]["rows"]
    assert [Decimal(r["amount"]) for r in rows] == list(map(Decimal, expected))
    assert len(calls) == 1
    assert_proof(result, "out")


async def test_union_projects_public_fields_with_their_hidden_currency_coordinates():
    from dataclasses import replace

    from vestry.vql.catalog import Catalog

    service, _ = engine(n=2, currencies=["HKD", "USD"])
    original = service.catalog.resolve("transaction")

    async def equal_amounts(parameters):
        data = await original.execute(parameters)
        for row in data["items"]:
            row["amount"] = "1"
        return data

    service.catalog = Catalog([replace(original, execute=equal_amounts)])
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "hkd",
                    "source": "t",
                    "columns": ["amount"],
                    "where": [{"field": "currency", "op": "eq", "value": "HKD"}],
                },
                {
                    "name": "usd",
                    "source": "t",
                    "columns": ["amount"],
                    "where": [{"field": "currency", "op": "eq", "value": "USD"}],
                },
            ],
            "unions": [{"name": "both", "sources": ["hkd", "usd"], "distinct": True}],
        }
    )
    assert list(result["items"]["both"]["columns"]) == ["amount"]
    assert len(result["items"]["both"]["rows"]) == 2
    observations = {o["locator"]: o for o in observation_records(result)}
    assert {
        observations[row["cells"]["amount"]]["currency"]
        for row in result["items"]["both"]["rows"]
    } == {"HKD", "USD"}
    assert_proof(result, "both")


async def test_repeated_distinct_union_owns_a_flat_selection_graph():
    import json

    service, _ = engine(n=1)
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "unions": [
                {
                    "name": f"u{i}",
                    "sources": ["t" if i == 0 else f"u{i - 1}"] * 2,
                    "distinct": True,
                }
                for i in range(10)
            ],
        }
    )
    item = result["items"]["u9"]
    assert len(item["rows"]) == 1
    scope_bytes = len(json.dumps(item["scope"]))
    print({"distinct_unions": 10, "rows": 1, "scope_bytes": scope_bytes})
    assert scope_bytes < 10000
    assert_proof(result, "u9")


async def test_distinct_union_preserves_both_numeric_scale_witnesses():
    from dataclasses import replace

    from vestry.vql.catalog import Catalog

    service, _ = engine(n=1)
    template = service.catalog.resolve("transaction")

    def reader(amount):
        async def read(parameters):
            data = await template.execute(parameters)
            data["items"][0]["amount"] = amount
            return data

        return read

    service.catalog = Catalog(
        [
            replace(template, domain=domain, producer=domain, execute=reader(amount))
            for domain, amount in (("transaction", "1.0"), ("subscription", "1.00"))
        ]
    )
    result = await service.execute(
        {
            "queries": [
                {"name": "a", "domain": "transaction"},
                {"name": "b", "domain": "subscription"},
            ],
            "views": [
                {"name": "x", "source": "a", "columns": ["amount"]},
                {"name": "y", "source": "b", "columns": ["amount"]},
            ],
            "unions": [{"name": "distinct", "sources": ["x", "y"], "distinct": True}],
        }
    )
    assert len(result["items"]["distinct"]["rows"]) == 1
    raw_sources = [s for s in result["sources"] if s["producer"] != "vql.expression"]
    assert len(raw_sources) == 2
    assert all(len(source["data"]["items"]) == 1 for source in raw_sources)
    proof = assert_proof(result, "distinct")
    (formula,) = (f for f in proof.attribution.formulas if f.kind == "distinct_value")
    assert len(set(formula.input_evidence_ids)) == 2


async def test_filter_between_unions_preserves_bag_members_and_flat_scope():
    service, calls = engine(n=4)
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "unions": [
                {"name": "twice", "sources": ["t", "t"]},
                {"name": "combined", "sources": ["selected", "t"]},
            ],
            "views": [
                {
                    "name": "selected",
                    "source": "twice",
                    "where": [{"field": "amount", "op": "gte", "value": "3"}],
                },
                {
                    "name": "totals",
                    "source": "combined",
                    "aggregates": [
                        {"name": "amount", "op": "sum", "field": "amount"},
                        {"name": "count", "op": "count"},
                    ],
                },
            ],
        }
    )
    row = scalar_datasets(result)["totals"]["rows"][0]
    assert Decimal(row["amount"]) == 24 and Decimal(row["count"]) == 8
    assert (
        len(calls)
        == len([s for s in result["sources"] if s["producer"] == "transactions"])
        == 1
    )
    assert len(result["sources"][0]["data"]["items"]) == 4
    assert_proof(result, "totals")


@pytest.mark.parametrize("partition", [[], ["currency"]])
async def test_window_composition_values_and_complete_sources(partition):
    service, calls = engine()
    functions = [
        {
            "name": op + "_value",
            "op": op,
            **(
                {"field": "amount"}
                if op not in {"row_number", "rank", "dense_rank"}
                else {}
            ),
        }
        for op in (
            "sum",
            "mean",
            "min",
            "max",
            "count",
            "lag",
            "lead",
            "first",
            "last",
            "row_number",
            "rank",
            "dense_rank",
        )
    ]
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "partition_by": partition,
                    "order_by": [{"field": "amount"}],
                    "rows": [-1, 0],
                    "functions": functions,
                }
            ],
        }
    )
    rows = scalar_datasets(result)["w"]["rows"]
    assert [Decimal(r["sum_value"]) for r in rows] == list(map(Decimal, [1, 3, 5, 7]))
    assert [Decimal(r["mean_value"]) for r in rows] == list(
        map(Decimal, ["1", "1.5", "2.5", "3.5"])
    )
    assert [r.get("lag_value") for r in rows] == [None, "1", "2", "3"]
    assert [r.get("lead_value") for r in rows] == ["2", "3", "4", None]
    assert [Decimal(r["first_value"]) for r in rows] == list(map(Decimal, [1, 1, 2, 3]))
    assert [Decimal(r["last_value"]) for r in rows] == list(map(Decimal, [1, 2, 3, 4]))
    for op in ("rank", "dense_rank", "row_number"):
        assert [Decimal(r[op + "_value"]) for r in rows] == list(
            map(Decimal, [1, 2, 3, 4])
        )
    assert len(calls) == 1
    assert_proof(result, "w")


async def test_window_filter_does_not_filter_its_input_frame():
    service, calls = engine()
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "order_by": [{"field": "amount"}],
                    "rows": [-1, 0],
                    "functions": [{"name": "rolling", "op": "sum", "field": "amount"}],
                }
            ],
            "views": [
                {
                    "name": "out",
                    "source": "w",
                    "where": [{"field": "amount", "op": "eq", "value": "4"}],
                }
            ],
        }
    )
    assert Decimal(scalar_datasets(result)["out"]["rows"][0]["rolling"]) == 7
    assert len(calls) == 1
    assert_proof(result, "out")


async def test_window_mixed_currencies_require_partition_or_conversion():
    service, _ = engine(currencies=["HKD", "USD"])
    query = {
        "queries": [{"name": "t", "domain": "transaction"}],
        "windows": [
            {
                "name": "w",
                "source": "t",
                "partition_by": ["currency"],
                "order_by": [{"field": "amount"}],
                "functions": [{"name": "total", "op": "sum", "field": "amount"}],
            }
        ],
    }
    result = await service.execute(query)
    rows = scalar_datasets(result)["w"]["rows"]
    assert {Decimal(r["amount"]): Decimal(r["total"]) for r in rows} == {
        Decimal(1): Decimal(1),
        Decimal(2): Decimal(2),
        Decimal(3): Decimal(4),
        Decimal(4): Decimal(6),
    }
    assert_proof(result, "w")
    query["windows"][0]["partition_by"] = []
    with pytest.raises(ValueError, match="different identities"):
        await service.execute(query)


async def test_window_rank_peers_and_nulls_keep_source_identity():
    from dataclasses import replace

    from tests.vql.test_domain_protocol import extractor
    from vestry.vql.catalog import Catalog

    service, _ = engine()
    relation = service.catalog.resolve("transaction")
    original = relation.execute

    async def read(parameters):
        data = await original(parameters)
        for row, value in zip(data["items"], ["1", "2", "2", None], strict=True):
            row["amount"] = value
        return data

    def extract(data):
        return [
            o
            for index, row in enumerate(data["items"])
            if row["amount"] is not None
            for o in extractor({"items": [row]})
            for o in [o.model_copy(update={"locator": f"items.{index}.amount"})]
        ]

    service.catalog = Catalog([replace(relation, execute=read, extractors=(extract,))])
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "order_by": [{"field": "amount"}],
                    "functions": [
                        {"name": op, "op": op}
                        for op in ("row_number", "rank", "dense_rank")
                    ],
                }
            ],
        }
    )
    rows = scalar_datasets(result)["w"]["rows"]
    assert [Decimal(r["rank"]) for r in rows] == list(map(Decimal, [1, 2, 2, 4]))
    assert [Decimal(r["dense_rank"]) for r in rows] == list(map(Decimal, [1, 2, 2, 3]))
    assert rows[-1]["amount"] is None
    assert_proof(result, "w")


@pytest.mark.parametrize(
    "bounds",
    [(None, 0), (0, None), (None, None), (0, 0), (-2, 1), (2, 4), (-4, -2), (10, 12)],
)
async def test_window_frames_match_independent_decimal_reductions(bounds):
    from decimal import localcontext

    service, _ = engine(n=9)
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
                        {"name": op, "op": op, "field": "amount"}
                        for op in (
                            "sum",
                            "mean",
                            "count",
                            "min",
                            "max",
                            "first",
                            "last",
                        )
                    ],
                }
            ],
        }
    )
    rows = scalar_datasets(result)["w"]["rows"]
    for i, row in enumerate(rows):
        start, end = bounds
        left = max(0, i + start) if start is not None else 0
        right = min(8, i + end) if end is not None else 8
        values = list(map(Decimal, range(left + 1, right + 2))) if left <= right else []
        expected = {
            "sum": sum(values, Decimal(0)) if values else None,
            "count": Decimal(len(values)),
            "min": min(values) if values else None,
            "max": max(values) if values else None,
            "first": values[0] if values else None,
            "last": values[-1] if values else None,
        }
        with localcontext() as ctx:
            ctx.prec = 38
            expected["mean"] = expected["sum"] / len(values) if values else None
        for field, value in expected.items():
            assert (
                Decimal(row[field]) if row.get(field) is not None else None
            ) == value, (i, field, bounds, row)
    assert_proof(result, "w")


async def test_current_row_count_windows_keep_every_output_and_exact_members(
    monkeypatch,
):
    from vestry.vql import window_proof

    fingerprints = []
    original = window_proof.scope_fingerprint

    def observed(scope):
        fingerprints.append(scope)
        return original(scope)

    monkeypatch.setattr(window_proof, "scope_fingerprint", observed)
    service, calls = engine(n=2000)
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "order_by": [{"field": "amount"}],
                    "rows": [0, 0],
                    "functions": [{"name": "n", "op": "count", "field": "amount"}],
                }
            ],
            "views": [{"name": "out", "source": "w", "columns": ["n"]}],
        }
    )
    rows = scalar_datasets(result)["out"]["rows"]
    assert len(rows) == 2000 and len(calls) == 1
    assert all(Decimal(row["n"]) == 1 for row in rows)
    assert len(result["sources"][0]["data"]["items"]) == 2000
    assert len(fingerprints) == 1  # One partition frontier, not one hash per row/block.
    assert_proof(result, "out")


@pytest.mark.parametrize(
    "op", ["lag", "lead", "first", "last", "sum", "mean", "min", "max"]
)
@pytest.mark.parametrize("native", [False, True])
async def test_window_financial_coordinates_follow_selected_members_into_conversion(
    op, native
):
    from dataclasses import replace

    from tests.vql.test_quantity_derivations import quantities_engine
    from vestry.vql.catalog import Catalog

    service, _ = quantities_engine()
    original = service.catalog.resolve("transaction")

    async def currencies(parameters):
        data = await original.execute(parameters)
        for i, row in enumerate(data["items"]):
            row["currency"] = "USD" if i % 2 == 0 else "HKD"
        return data

    async def native_currencies(parameters):
        from datetime import date

        from pydantic_core import to_jsonable_python
        from sqlalchemy import Date, Numeric, String, column, select, values

        from vestry.vql.native_plan import NativeSource

        data = await currencies(parameters)
        names = (
            "transaction_id",
            "description",
            "amount",
            "currency",
            "account_id",
            "date",
        )
        source = values(
            *(
                column(
                    name,
                    Numeric if name == "amount" else Date if name == "date" else String,
                )
                for name in names
            ),
            name="window_source",
        ).data(
            [
                tuple(
                    Decimal(row[name])
                    if name == "amount"
                    else date.fromisoformat(row[name])
                    if name == "date"
                    else row[name]
                    for name in names
                )
                for row in data["items"]
            ]
        )
        return NativeSource(
            select(source),
            ("transaction_id",),
            lambda rows: {
                "items": to_jsonable_python(rows),
                "query_scope": data["query_scope"],
            },
        )

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=native_currencies if native else currencies,
                columns={
                    **original.columns,
                    "amount": {"type": "quantity", "currency_field": "currency"},
                },
            ),
            service.catalog.resolve("financial", "fx"),
        ]
    )
    result = await service.execute(
        {
            "queries": [
                {"name": "t", "domain": "transaction"},
                {"name": "rates", "domain": "financial", "view": "fx"},
            ],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "order_by": [{"field": "transaction_id"}],
                    "rows": [-1, -1],
                    "functions": [{"name": "selected", "op": op, "field": "amount"}],
                }
            ],
            "views": [
                {
                    "name": "out",
                    "source": "w",
                    "where": [
                        {
                            "field": "transaction_id",
                            "op": "eq",
                            "value": "t0" if op == "lead" else "t1",
                        }
                    ],
                    "derive": [
                        {
                            "name": "hkd",
                            "op": "expression",
                            "expression": "convert_currency(selected, 'HKD', rates)",
                        }
                    ],
                    "columns": ["hkd"],
                }
            ],
        }
    )
    value = scalar_datasets(result)["out"]["rows"][0]["hkd"]
    assert Decimal(value) == (Decimal("20") if op == "lead" else Decimal("156.92"))
    assert_proof(result, "out")


@pytest.mark.parametrize(
    "op", ["lag", "lead", "first", "last", "sum", "mean", "min", "max"]
)
async def test_window_rate_cadence_follows_members_into_period_conversion(op):
    from dataclasses import replace
    from decimal import localcontext

    from tests.vql.test_quantity_derivations import quantities_engine
    from vestry.vql.catalog import Catalog

    service, _ = quantities_engine()
    original = service.catalog.resolve("transaction")

    def cadence(data):
        return [
            observation.model_copy(
                update={"per_unit": "month" if i % 2 == 0 else "year"}
            )
            for i, observation in enumerate(original.extractors[0](data))
        ]

    service.catalog = Catalog([replace(original, extractors=(cadence,))])
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "order_by": [{"field": "transaction_id"}],
                    "rows": [-1, -1],
                    "functions": [{"name": "selected", "op": op, "field": "amount"}],
                }
            ],
            "views": [
                {
                    "name": "out",
                    "source": "w",
                    "where": [
                        {
                            "field": "transaction_id",
                            "op": "eq",
                            "value": "t0" if op == "lead" else "t1",
                        }
                    ],
                    "derive": [
                        {
                            "name": "monthly",
                            "op": "expression",
                            "expression": "period_equivalent(selected, 'month')",
                        }
                    ],
                    "columns": ["monthly"],
                }
            ],
        }
    )
    value = scalar_datasets(result)["out"]["rows"][0]["monthly"]
    with localcontext() as context:
        context.prec = 28
        expected = Decimal("20") / 12 if op == "lead" else Decimal("20")
    assert Decimal(value) == expected
    assert_proof(result, "out")


@pytest.mark.parametrize("count", [100, 2000])
async def test_cumulative_window_source_graph_scales_linearly(count):
    import json
    from time import perf_counter

    service, calls = engine(n=count)
    start = perf_counter()
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "w",
                    "source": "t",
                    "order_by": [{"field": "amount"}],
                    "functions": [
                        {"name": op, "op": op, "field": "amount"}
                        for op in ("sum", "mean", "count", "min", "max")
                    ]
                    + [{"name": "rank", "op": "rank"}],
                }
            ],
            "views": [
                {
                    "name": "last",
                    "source": "w",
                    "order_by": [{"field": "amount", "descending": True}],
                    "limit": 1,
                }
            ],
        }
    )
    row = scalar_datasets(result)["last"]["rows"][0]
    assert Decimal(row["sum"]) == Decimal(count * (count + 1) // 2)
    assert Decimal(row["mean"]) == Decimal(count + 1) / 2
    assert Decimal(row["count"]) == count and Decimal(row["rank"]) == count
    assert len(calls) == 1
    metrics = {
        "rows": count,
        "query_seconds": perf_counter() - start,
        "observations": len(observation_records(result)),
        "bytes": len(json.dumps(result)),
    }
    print(metrics)
    assert len(observation_records(result)) < count * 12
    assert_proof(result, "last")


@pytest.mark.parametrize("distinct", [False, True])
@pytest.mark.parametrize("aliased", [False, True])
async def test_union_keeps_mixed_currency_through_calculation_and_reuse(
    distinct, aliased
):
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_native_compounding import assumption

    service, _ = engine()
    runtime = NativeRuntime(service)
    base = {
        "inputs": [assumption("us", "10", "USD"), assumption("hk", "10", "HKD")],
        "unions": [
            {
                "name": "money",
                "sources": ["x", "y"] if aliased else ["us", "hk"],
                "distinct": distinct,
            }
        ],
    }
    if aliased:
        base["metrics"] = [
            {"name": "x", "expression": "us"},
            {"name": "y", "expression": "hk"},
        ]
    union = (await runtime.query({**base, "outputs": ["money"]})).result["items"][
        "money"
    ]
    assert list(union["columns"]) == ["value"]
    assert "currency" not in union["columns"]["value"]
    assert "currency_field" not in union["columns"]["value"]
    computed = {
        "views": [
            {
                "name": "doubled",
                "source": "money",
                "columns": ["amount"],
                "derive": [
                    {"name": "amount", "op": "expression", "expression": "value * 2"}
                ],
            }
        ],
        "outputs": ["doubled"],
    }
    for inputs in [
        base,
        {"reuse": [{"name": "money", "result_id": union["result_id"]}]},
    ]:
        result = (await runtime.query({**inputs, **computed})).result["items"][
            "doubled"
        ]
        index = runtime.run.reference_index()
        amounts = [
            index.evidence_for_reference(row["amount"]["ref"]).quantity
            for row in result["rows"]
        ]
        assert sorted((q.currency, q.decimal_value) for q in amounts) == [
            ("HKD", Decimal(20)),
            ("USD", Decimal(20)),
        ]
        answer = AnswerAttributor.compile_results(
            references=(result["ref"],), evidence=runtime.run.freeze()
        )
        report = verify_answer_snapshot(
            answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
        )
        assert report.status == "passed"


@pytest.mark.parametrize(("distinct", "expected"), [(False, 8), (True, 4)])
async def test_projection_after_union_preserves_set_cardinality(distinct, expected):
    service, _ = engine(n=4)
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "unions": [{"name": "u", "sources": ["tx", "tx"], "distinct": distinct}],
            "views": [{"name": "currencies", "source": "u", "columns": ["currency"]}],
            "outputs": ["currencies"],
        }
    )
    assert len(bundle["items"]["currencies"]["rows"]) == expected
    assert_proof(bundle, "currencies")


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("reused", [False, True])
async def test_union_accepts_the_same_declared_source_with_and_without_rows(
    reverse, reused
):
    from dataclasses import replace

    from vestry.vql.catalog import Catalog
    from vestry.vql.contracts import Program

    service, _ = engine(n=1)
    original = service.catalog.resolve("transaction")

    async def full(parameters):
        result = await original.execute(parameters)
        result["items"][0]["flag"] = True
        return result

    async def empty(parameters):
        return {**await full(parameters), "items": [], "availability": "empty"}

    full_relation = replace(
        original,
        execute=full,
        columns={**original.columns, "flag": {"type": "boolean"}},
    )
    service.catalog = Catalog(
        [
            full_relation,
            replace(full_relation, view="empty", producer="empty", execute=empty),
        ]
    )
    queries = [
        {"name": "full", "domain": "transaction"},
        {"name": "none", "domain": "transaction", "view": "empty"},
    ]
    branches = ["none", "full"] if reverse else ["full", "none"]
    plan = {"unions": [{"name": "u", "sources": branches}], "outputs": ["u"]}
    if reused:
        receipts = await service.execute(
            {"queries": queries, "outputs": ["full", "none"]}
        )
        saved = receipts["items"]["full"]
        assert saved["columns"]["flag"]["type"] == "boolean"
        program = Program.model_validate(
            {
                **plan,
                "queries": [queries[1]],
                "reuse": [{"name": "full", "result_id": saved["result_id"]}],
            }
        )
        result = await service.execute_prepared(
            service.prepare(program, reused={"full": (receipts, "full")})
        )
    else:
        result = await service.execute({**plan, "queries": queries})
    item = result["items"]["u"]
    assert item["columns"]["transaction_id"]["type"] == "string"
    assert item["columns"]["flag"]["type"] == "boolean"
    assert item["columns"]["amount"]["measure"] == "cash_flow_amount"
    rows = scalar_datasets(result)["u"]["rows"]
    assert [(r["transaction_id"], r["flag"], Decimal(r["amount"])) for r in rows] == [
        ("t0", True, Decimal(1))
    ]
    assert_proof(result, "u")


@pytest.mark.parametrize(
    "shapes",
    [
        [{"type": "string"}, {"type": "boolean"}],
        [
            {"type": "quantity"},
            {"type": "quantity", "measure": "cash_flow_amount"},
            {"type": "quantity", "measure": "account_balance"},
        ],
    ],
)
def test_union_rejects_contradictory_declared_types_even_with_unconstrained_branch(
    shapes,
):
    from vestry.vql.quantity_types import union_columns

    with pytest.raises(ValueError, match="Union field 'value' has incompatible"):
        union_columns([{"value": shape} for shape in shapes])
