from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine as source_engine
from tests.vql.test_domain_protocol import materialize
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.observation_storage import observation_records


def engine():
    service, calls = source_engine()
    relation = service.catalog.resolve("transaction")

    def extract(data):
        return [
            o.model_copy(update={"kind": "metric"})
            for o in relation.extractors[0](data)
        ]

    service.catalog = Catalog([replace(relation, extractors=(extract,))])
    return service, calls


def program():
    return {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "views": [
            {
                "name": "all",
                "source": "tx",
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
            },
            {
                "name": "selected",
                "source": "tx",
                "where": [{"field": "amount", "op": "lte", "value": "2"}],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
            },
        ],
        "metrics": [
            {
                "name": "difference",
                "expression": "all.total - selected.total",
            }
        ],
        "outputs": ["difference"],
    }


@pytest.mark.asyncio
async def test_native_metric_preserves_different_populations_and_replays():
    service, calls = engine()
    bundle = await service.execute(program())
    assert len(calls) == 1
    assert Decimal(scalar_datasets(bundle)["difference"]["rows"][0]["value"]) == 7
    snapshot, projected = materialize(bundle)
    result = projected["items"]["difference"]
    selections = [
        item["scope"]["selection"]["where"]
        for item in result["scope"]["inputs"].values()
    ]
    assert [] in selections
    assert [
        {"field": "amount", "op": "lte", "value": "2", "negate": False}
    ] in selections
    assert "member_keys" not in str(result["scope"])
    assert Decimal(result["rows"][0]["value"]) == Decimal("7")
    answer = AnswerAttributor.compile_results(
        references=(result["ref"],), evidence=snapshot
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


@pytest.mark.asyncio
async def test_metric_cannot_pick_one_row_implicitly():
    service, _ = engine()
    query = program()
    query["metrics"][0]["expression"] = "tx.amount - selected.total"
    with pytest.raises(ValueError, match="requires one row"):
        await service.execute(query)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "selection",
    [{"limit": 0}, {"where": [{"field": "amount", "op": "gt", "value": 100}]}],
)
async def test_empty_scalar_selection_preserves_sql_null_and_selected_source(selection):
    service, calls = engine()
    relation = service.catalog.resolve("transaction")
    service.catalog = Catalog(
        [
            replace(
                relation,
                columns={
                    **relation.columns,
                    "amount": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency": "HKD",
                    },
                },
            )
        ]
    )
    request = {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "views": [{"name": "selected", "source": "tx", **selection}],
        "metrics": [
            {"name": "scalar", "expression": "selected.amount"},
            {"name": "composed", "expression": "scalar * 2"},
        ],
        "outputs": ["selected", "scalar", "composed"],
    }
    bundle = await service.execute(request)
    assert len(calls) == 1
    assert bundle["items"]["selected"]["rows"] == []
    for name in ("scalar", "composed"):
        item = bundle["items"][name]
        assert scalar_datasets(bundle)[name]["rows"] == [{"value": None}]
        assert item["columns"]["value"]["currency"] == "HKD"
        assert item["columns"]["value"]["nullable"] is True
        scopes = list(item["scope"]["inputs"].values())
        assert len(scopes) == 1
        assert scopes[0]["scope"]["operators"][0]["limit"] == selection.get("limit")
        assert bool(scopes[0]["scope"]["operators"][0]["where"]) == bool(
            selection.get("where")
        )

    snapshot, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=tuple(projected["items"][n]["ref"] for n in request["outputs"]),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=request,
        payload=bundle,
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert checked.status == "passed", checked.model_dump(mode="json")
    reused = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [{"name": "saved", "result_id": "v1"}],
                    "metrics": [{"name": "again", "expression": "saved * 3"}],
                }
            ),
            reused={"saved": (bundle, "scalar")},
        )
    )
    assert scalar_datasets(reused)["again"]["rows"] == [{"value": None}]
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("coordinate", ["difference", "difference.value"])
async def test_metric_dependency_is_order_independent_and_reusable(coordinate):
    service, calls = engine()
    query = program()
    query["metrics"].insert(
        0,
        {
            "name": "twice",
            "expression": f"{coordinate} * 2",
        },
    )
    query["outputs"] = ["twice"]
    bundle = await service.execute(query)
    assert Decimal(scalar_datasets(bundle)["twice"]["rows"][0]["value"]) == 14
    reused = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [{"name": "old", "result_id": "v1"}],
                    "metrics": [{"name": "again", "expression": "old / 2"}],
                }
            ),
            reused={"old": (bundle, "twice")},
        )
    )
    assert Decimal(scalar_datasets(reused)["again"]["rows"][0]["value"]) == 7
    assert len(calls) == 1
    materialize(reused)


@pytest.mark.asyncio
@pytest.mark.parametrize("depth", [3, 6, 9])
async def test_shared_metric_graph_retains_selections_without_recursive_copies(
    depth, monkeypatch
):
    import json

    import vestry.vql.metrics as metrics

    fingerprints = []
    fingerprint = metrics.scope_fingerprint

    def record(scope):
        fingerprints.append(scope)
        return fingerprint(scope)

    monkeypatch.setattr(metrics, "scope_fingerprint", record)
    service, calls = engine()
    query = program()
    query["metrics"] = [
        {"name": "a0", "expression": "all.total + selected.total"},
        {"name": "b0", "expression": "all.total - selected.total"},
    ]
    expected_a, expected_b = Decimal(13), Decimal(7)
    for index in range(1, depth + 1):
        query["metrics"].extend(
            (
                {
                    "name": f"a{index}",
                    "expression": f"a{index - 1}.value + b{index - 1}.value",
                },
                {
                    "name": f"b{index}",
                    "expression": f"a{index - 1}.value - b{index - 1}.value",
                },
            )
        )
        expected_a, expected_b = expected_a + expected_b, expected_a - expected_b
    query["outputs"] = [f"a{depth}", f"b{depth}"]
    bundle = await service.execute(query)
    assert len(calls) == 1
    assert len(fingerprints) == 2 * (depth + 1)
    rows = scalar_datasets(bundle)
    for name, expected in ((f"a{depth}", expected_a), (f"b{depth}", expected_b)):
        assert Decimal(rows[name]["rows"][0]["value"]) == expected
        scope = bundle["items"][name]["scope"]
        assert len(scope["inputs"]) == 2
        assert len(json.dumps(scope)) < 5000
    assert max(len(o["label"]) for o in observation_records(bundle)) < 200

    snapshot, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=tuple(projected["items"][name]["ref"] for name in query["outputs"]),
        evidence=snapshot,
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


@pytest.mark.parametrize(
    "expression",
    ["all.total - missing.value", "all.missing", "difference.value", "v1 + 2"],
)
def test_metric_invalid_dependencies_fail_before_reads(expression):
    service, calls = engine()
    query = program()
    query["metrics"][0]["expression"] = expression
    with pytest.raises(ValueError):
        service.prepare(Program.model_validate(query))
    assert calls == []


def test_metric_variables_are_not_rebound_as_evidence_aliases():
    from vestry.attribution.references import (
        model_references_in,
        rebind_model_references,
    )

    query = {
        "reuse": [{"name": "prior", "result_id": "v1"}],
        "metrics": [
            {
                "name": "d",
                "expression": "v1.amount * 2",
            }
        ],
    }
    assert model_references_in(query) == set()
    changed = rebind_model_references(query, {"v1": "v7"})
    assert changed["reuse"][0]["result_id"] == "v1"
    assert changed["metrics"] == query["metrics"]


@pytest.mark.asyncio
async def test_percentage_presentation_preserves_exact_value_and_replays():
    service, _ = engine()
    query = program()
    query["metrics"][0]["expression"] = "selected.total / all.total * 100 / 7"
    bundle = await service.execute(query)
    snapshot, projected = materialize(bundle)
    result = projected["items"]["difference"]
    assert Decimal(result["rows"][0]["value"]).quantize(Decimal(".01")) == Decimal(
        "4.29"
    )
    answer = AnswerAttributor.compile_results(
        references=(result["ref"],), evidence=snapshot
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


def test_duration_metric_displays_its_inferred_time_unit():
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.vql.contracts import Metric
    from vestry.vql.metrics import bind_metric
    from vestry.vql.quantity_types import expression_type

    items = {}
    observations = {}
    for name, per_unit, amount in (("amount", None, "100"), ("rate", "month", "3")):
        observations[name] = EvidenceObservation(
            source="ledger",
            kind="metric",
            label=name,
            locator=name,
            numeric_value=Decimal(amount),
            unit="currency",
            currency="HKD",
            per_unit=per_unit,
            display_value=f"{amount} HKD" + ("/month" if per_unit else ""),
            metadata={},
        )
        items[name] = {
            "rows": [{"cells": {"value": name}}],
            "columns": {
                "value": {
                    "type": "quantity",
                    "currency": "HKD",
                    "per_unit": per_unit,
                }
            },
            "meaning": name,
            "scope": {},
            "source_paths": [],
            "availability": "available",
            "coverage": "complete",
        }
    metric = Metric(
        name="duration",
        expression="amount.value / rate.value",
    )
    result = bind_metric(
        metric,
        items,
        observations,
        {},
        Decimal("33.333333333333333333333333333333333333"),
        expression_type(
            metric.bound.expression,
            [item["columns"]["value"] for item in items.values()],
        ),
        {},
    )
    observed = observations[result["rows"][0]["cells"]["value"]]
    assert observed.unit == "month"
    assert observed.display_value == "33.33 month"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unit,period,count,expression,expected",
    [
        ("HKD/month", "month", 3, "all.total / window.duration", Decimal(10) / 3),
        ("HKD/year", "year", 2, "all.total / window.duration", Decimal(5)),
        ("HKD", "month", 3, "all.total", Decimal(10)),
    ],
)
async def test_metric_typed_duration_survives_transport_and_source_replay(
    unit,
    period,
    count,
    expression,
    expected,
):
    from vestry.vql.contracts import validate_bundle

    service, _ = engine()
    transaction = service.catalog.resolve("transaction")

    async def read_window(_):
        return {"window": {"duration": count}}

    def extract_window(_):
        return [
            EvidenceObservation(
                source="ledger",
                kind="metric",
                label="Selected calendar periods",
                numeric_value=Decimal(count),
                unit=period,
                display_value=f"{count} {period}",
                locator="window.duration",
            )
        ]

    service.catalog = Catalog(
        [
            transaction,
            replace(
                transaction,
                domain="financial",
                view="cashflow_summary",
                producer="cashflow_window",
                execute=read_window,
                extractors=(extract_window,),
                rows="window",
                keys=(),
                columns={"duration": {"type": "quantity"}},
                default_columns=("duration",),
            ),
        ]
    )
    query = program()
    query["queries"].append(
        {"name": "window", "domain": "financial", "view": "cashflow_summary"}
    )
    query["metrics"] = [{"name": "difference", "expression": expression}]
    bundle = validate_bundle(await service.execute(query))
    snapshot, projected = materialize(bundle)
    locator = bundle["items"]["difference"]["rows"][0]["cells"]["value"]
    output = next(e for e in snapshot.evidence if e.locator == locator)
    assert abs(output.quantity.decimal_value - expected) < Decimal("1e-25")
    assert output.quantity.currency == "HKD"
    assert output.quantity.per_unit == (unit.partition("/")[2] or None)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["difference"]["ref"],),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=query,
        payload=bundle,
    )
    assert (
        verify_answer_snapshot(
            answer,
            interaction_id="vql-test",
            source_snapshots=(proof,),
        ).status
        == "passed"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "expression,currency,dimension",
    [
        ("all.total", "HKD", "currency"),
        ("all.total / 1", "HKD", "currency"),
        ("all.total * 1", "HKD", "currency"),
        ("sum(tx.amount) / 4", "HKD", "currency"),
        ("mean(tx.amount)", "HKD", "currency"),
        ("all.total / selected.total", None, "ratio"),
        ("all.total / (selected.total * 1)", None, "ratio"),
        ("all.total * 0.13", "HKD", "currency"),
    ],
)
async def test_metric_arithmetic_preserves_operand_units(
    expression, currency, dimension
):
    service, _ = engine()
    query = program()
    query["metrics"] = [{"name": "difference", "expression": expression}]
    bundle = await service.execute(query)
    snapshot, _ = materialize(bundle)
    locator = bundle["items"]["difference"]["rows"][0]["cells"]["value"]
    output = next(e for e in snapshot.evidence if e.locator == locator)
    assert output.quantity.currency == currency
    assert output.quantity.dimension == dimension
    assert output.quantity.per_unit is None


@pytest.mark.asyncio
async def test_difference_of_percentages_keeps_percentage_points_through_publication():
    service, _ = engine()
    query = program()
    query["metrics"] = [
        {"name": "first", "expression": "selected.total / all.total * 100"},
        {"name": "second", "expression": "first.value / 2"},
        {"name": "difference", "expression": "first.value - second.value"},
    ]
    bundle = await service.execute(query)
    snapshot, projected = materialize(bundle)
    result = projected["items"]["difference"]
    answer = AnswerAttributor.compile_results(
        references=(result["ref"],), evidence=snapshot
    )
    assert "15.00 pp" in answer.document.plain_text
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


@pytest.mark.asyncio
async def test_identity_metric_is_a_projection_with_original_evidence_and_scope():
    service, _ = engine()
    request = program()
    request["metrics"] = [{"name": "renamed", "expression": "all.total"}]
    request["outputs"] = ["all", "renamed"]
    bundle = await service.execute(request)
    source, renamed = (bundle["items"][n] for n in ("all", "renamed"))
    assert renamed["rows"][0]["cells"]["value"] == source["rows"][0]["cells"]["total"]
    assert renamed["scope"] == source["scope"]
    assert renamed["result_id"] != source["result_id"]
    assert "renamed" not in bundle.get("derived", {})
    snapshot, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["renamed"]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=request,
        payload=bundle,
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert checked.status == "passed", checked.model_dump(mode="json")


@pytest.mark.asyncio
async def test_metrics_share_column_reduction_and_complete_member_proof(monkeypatch):
    service, calls = source_engine(n=2000)
    aggregates = []
    aggregate = service._aggregate

    def measured(view, *args, **kwargs):
        aggregates.append(view)
        return aggregate(view, *args, **kwargs)

    monkeypatch.setattr(service, "_aggregate", measured)
    request = {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "metrics": [
            {"name": "total", "expression": "sum(tx.amount)"},
            {"name": "half", "expression": "sum(tx.amount) / 2"},
            {"name": "twice", "expression": "sum(tx.amount) * 2"},
        ],
        "outputs": ["total", "half", "twice"],
    }
    bundle = await service.execute(request)
    snapshot, projected = materialize(bundle)
    results = projected["items"]
    assert [
        Decimal(results[name]["rows"][0]["value"]) for name in request["outputs"]
    ] == [
        Decimal(2001000),
        Decimal(1000500),
        Decimal(4002000),
    ]
    answer = AnswerAttributor.compile_results(
        references=tuple(results[name]["ref"] for name in request["outputs"]),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=request,
        payload=bundle,
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert checked.status == "passed", checked.model_dump(mode="json")
    assert len(bundle["sources"][0]["data"]["items"]) == 2000
    assert len(calls) == 1
    assert len(aggregates) == 1


@pytest.mark.asyncio
async def test_terminal_null_retains_its_declared_financial_type():
    from tests.vql.test_quantity_derivations import quantities_engine

    engine, _ = quantities_engine(currency="USD")
    relation = engine.catalog.resolve("transaction")

    async def read(parameters):
        data = await relation.execute(parameters)
        data["items"][0]["amount"] = None
        return data

    def extract(data):
        data = {
            **data,
            "items": [{**r, "amount": r["amount"] or "0"} for r in data["items"]],
        }
        return [
            q for q in relation.extractors[0](data) if q.locator != "items.0.amount"
        ]

    engine.catalog = Catalog(
        [
            replace(
                r,
                execute=read,
                extractors=(extract,),
                columns={
                    **r.columns,
                    "amount": {
                        "type": "quantity",
                        "nullable": True,
                        "unit": "currency",
                        "currency": "USD",
                        "per_unit": "month",
                    },
                },
            )
            if r is relation
            else r
            for r in engine.catalog
        ]
    )
    result = await engine.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "left",
                    "source": "t",
                    "where": [{"field": "transaction_id", "value": "t0"}],
                },
                {
                    "name": "right",
                    "source": "t",
                    "where": [{"field": "transaction_id", "value": "t1"}],
                },
            ],
            "metrics": [{"name": "added", "expression": "left.amount+right.amount"}],
            "outputs": ["added"],
        }
    )
    shape = result["items"]["added"]["columns"]["value"]
    assert shape["nullable"] is True
    assert shape["currency"] == "USD"
    assert shape["per_unit"] == "month"
