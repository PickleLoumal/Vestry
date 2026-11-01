"""Exact source values survive SQL composition and native answer publication."""

from dataclasses import replace

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine, materialize
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.source_locator import resolve_source_locator_context
from vestry.attribution.tool_evidence import source_value_matches
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program


def assert_exact_sources(bundle, name):
    snapshot, projected = materialize(bundle)
    restored = AttributionRunSnapshot.model_validate_json(snapshot.model_dump_json())
    AnswerAttributor.compile_results(
        references=(projected["items"][name]["ref"],), evidence=restored
    )
    by_locator = {item.locator: item for item in restored.evidence}
    for row in bundle["items"][name]["rows"]:
        for locator in row["cells"].values():
            item = by_locator[locator]
            raw = resolve_source_locator_context(bundle, locator).value
            assert source_value_matches(raw, item)


@pytest.mark.parametrize("declared", [True, {}, {"type": "string"}])
async def test_open_object_projection_uses_declared_json_schema(declared):
    service, _ = engine(n=1)
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        data["items"][0]["metadata"] = {"note": "  exact  "}
        return data

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=read,
                columns={
                    **original.columns,
                    "metadata": {
                        "type": "object",
                        "additionalProperties": declared,
                    },
                },
            )
        ]
    )
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [{"name": "out", "source": "t", "columns": ["metadata.note"]}],
        }
    )
    assert scalar_datasets(result)["out"]["rows"] == [{"metadata.note": "  exact  "}]
    assert_exact_sources(result, "out")


@pytest.mark.parametrize("value", ["", " ", "\n", "  original\r\ntext\t"])
async def test_exact_text_survives_filter_reuse_and_native_answer(value):
    service, _ = engine(n=2)
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        data["items"][0]["description"] = value
        return data

    service.catalog = Catalog([replace(original, execute=read)])
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "out",
                    "source": "t",
                    "columns": ["description"],
                    "where": [{"field": "description", "value": value}],
                }
            ],
        }
    )
    assert scalar_datasets(result)["out"]["rows"] == [{"description": value}]
    assert_exact_sources(result, "out")
    copied = await service.execute_prepared(
        service.prepare(
            Program.model_validate({"reuse": [{"name": "out", "result_id": "saved"}]}),
            reused={"out": (result, "out")},
        )
    )
    assert scalar_datasets(copied)["out"]["rows"] == [{"description": value}]
    assert_exact_sources(copied, "out")


@pytest.mark.parametrize(
    "value",
    [
        {},
        [],
        {"text": "  ", "nested": [None, False, "", {"n": 0}]},
        ["", " ", False, None, {"value": "a"}],
    ],
)
async def test_container_fields_survive_sql_reuse_and_independent_proof(value):
    service, _ = engine(n=1)
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        data["items"][0]["payload"] = value
        return data

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=read,
                columns={
                    **original.columns,
                    "payload": {
                        "type": "object" if isinstance(value, dict) else "array"
                    },
                },
            )
        ]
    )
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [{"name": "out", "source": "t", "columns": ["payload"]}],
        }
    )
    assert scalar_datasets(result)["out"]["rows"] == [{"payload": value}]
    assert_exact_sources(result, "out")
    copied = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [{"name": "saved", "result_id": "saved"}],
                    "views": [
                        {"name": "out", "source": "saved", "columns": ["payload"]}
                    ],
                }
            ),
            reused={"saved": (result, "out")},
        )
    )
    assert scalar_datasets(copied)["out"]["rows"] == [{"payload": value}]
    assert_exact_sources(copied, "out")


@pytest.mark.parametrize("op", ["sum", "mean", "min", "max"])
@pytest.mark.parametrize("metric", [False, True])
async def test_empty_aggregate_null_publishes_with_its_membership(op, metric):
    service, _ = engine(n=0)
    request = {"queries": [{"name": "t", "domain": "transaction"}]}
    if metric:
        request["metrics"] = [{"name": "out", "expression": f"{op}(t.amount)"}]
    else:
        request["views"] = [
            {
                "name": "out",
                "source": "t",
                "aggregates": [{"name": "value", "op": op, "field": "amount"}],
            }
        ]
    result = await service.execute(request)
    assert scalar_datasets(result)["out"]["rows"] == [{"value": None}]
    assert_exact_sources(result, "out")


@pytest.mark.parametrize("count", [0, 2], ids=["empty", "all-null"])
@pytest.mark.parametrize(
    ("expression", "unit"),
    [
        ("sum(t.amount)*2", "currency"),
        ("sum(t.amount)/2", "currency"),
        ("abs(sum(t.amount))", "currency"),
        ("round(sum(t.amount),2)", "currency"),
        ("sum(t.amount)+sum(t.amount)", "currency"),
        ("sum(t.amount)/sum(t.amount)", "ratio"),
    ],
)
async def test_nullable_scalar_composition_keeps_sql_value_and_result_type(
    count, expression, unit
):
    service, _ = engine(n=count)
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        for row in data["items"]:
            row["amount"] = None
        return data

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=read,
                extractors=(),
                columns={
                    **original.columns,
                    "amount": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency": "HKD",
                        "nullable": True,
                    },
                },
            )
        ]
    )
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "metrics": [{"name": "out", "expression": expression}],
        }
    )
    assert scalar_datasets(result)["out"]["rows"] == [{"value": None}]
    assert result["items"]["out"]["columns"]["value"]["unit"] == unit
    assert result["items"]["out"]["columns"]["value"]["nullable"]
    assert_exact_sources(result, "out")
    copied = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [{"name": "saved", "result_id": "saved"}],
                    "metrics": [{"name": "out", "expression": "saved.value*2"}],
                }
            ),
            reused={"saved": (result, "out")},
        )
    )
    assert scalar_datasets(copied)["out"]["rows"] == [{"value": None}]
    assert copied["items"]["out"]["columns"]["value"]["unit"] == unit
    assert_exact_sources(copied, "out")
