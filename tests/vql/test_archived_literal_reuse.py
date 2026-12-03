"""A saved relation must keep its source types when used with a newer writer."""

from dataclasses import replace

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine
from vestry.canonical_json import canonical_json_bytes
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.observation_storage import observation_records, pack_observations


async def captured(shape, values):
    service, _ = engine(n=len(values))
    relation = service.catalog.resolve("transaction")

    async def read(params):
        data = await relation.execute(params)
        for row, value in zip(data["items"], values, strict=True):
            row["v"] = value
        return data

    service.catalog = Catalog(
        [replace(relation, columns={**relation.columns, "v": shape}, execute=read)]
    )
    return await service.execute(
        {
            "queries": [{"name": "src", "domain": "transaction"}],
            "views": [{"name": "rows", "source": "src", "columns": ["v"]}],
            "outputs": ["rows"],
        }
    )


def prepare_union(service, archived, current):
    return service.prepare(
        Program.model_validate(
            {
                "reuse": [
                    {"name": name, "result_id": bundle["items"]["rows"]["result_id"]}
                    for name, bundle in (("old", archived), ("new", current))
                ],
                "unions": [{"name": "both", "sources": ["old", "new"]}],
                "outputs": ["old", "both"],
            }
        ),
        reused={"old": (archived, "rows"), "new": (current, "rows")},
    )


@pytest.mark.parametrize(
    ("shape", "value"),
    [
        ({"type": "string"}, "true"),
        ({"type": "boolean"}, True),
        ({"type": "string", "format": "date"}, "2026-11-10"),
        ({"type": "string", "format": "date-time"}, "2026-11-10T12:30:00+00:00"),
        ({"type": "string", "format": "uuid"}, "24a37e42-8d06-4732-9144-378d8e507acd"),
        ({"anyOf": [{"type": "boolean"}, {"type": "null"}]}, True),
    ],
)
async def test_reused_literal_uses_original_evidence_and_preserves_schema(shape, value):
    archived = await captured(shape, [value, None])
    current = await captured(shape, [value, None])
    # Before VES-1730 the writer replaced the top-level type with 'literal',
    # leaving source observations, format and the other column attributes intact.
    archived["items"]["rows"]["columns"]["v"]["type"] = "literal"
    original = canonical_json_bytes(archived)
    service, _ = engine()
    result = await service.execute_prepared(prepare_union(service, archived, current))
    assert result["items"]["old"]["result_id"] == archived["items"]["rows"]["result_id"]
    assert (
        result["items"]["both"]["columns"]["v"]
        == current["items"]["rows"]["columns"]["v"]
    )
    assert [r["v"] for r in scalar_datasets(result)["both"]["rows"]] == [
        value,
        None,
    ] * 2
    assert canonical_json_bytes(archived) == original


@pytest.mark.parametrize(
    ("old_shape", "old_values", "new_shape", "new_value", "mixed"),
    [
        ({"type": "boolean"}, [True], {"type": "string"}, "true", False),
        ({"type": "string"}, ["true"], {"type": "boolean"}, True, False),
        (
            {"type": "string"},
            ["2026-11-10"],
            {"type": "string", "format": "date"},
            "2026-11-10",
            False,
        ),
        (
            {"type": "string", "format": "date"},
            ["2026-11-10"],
            {"type": "string", "format": "date-time"},
            "2026-11-10T12:30:00+00:00",
            False,
        ),
        ({"type": "boolean"}, [], {"type": "boolean"}, True, False),
        ({"type": "boolean"}, [None], {"type": "boolean"}, True, False),
        ({"type": "boolean"}, [True, False], {"type": "boolean"}, True, True),
    ],
)
async def test_archive_never_infers_types_from_other_branch_or_lexical_values(
    old_shape,
    old_values,
    new_shape,
    new_value,
    mixed,
):
    archived = await captured(old_shape, old_values)
    current = await captured(new_shape, [new_value])
    archived["items"]["rows"]["columns"]["v"]["type"] = "literal"
    if mixed:
        cell = archived["items"]["rows"]["rows"][0]["cells"]["v"]
        records = observation_records(archived)
        next(r for r in records if r["locator"] == cell)["literal"]["datatype"] = (
            "string"
        )
        archived["observations"] = pack_observations(records)
    original = canonical_json_bytes(archived)
    service, _ = engine()
    with pytest.raises(
        ValueError, match="Union field 'v' has incompatible types or measures"
    ):
        prepare_union(service, archived, current)
    assert canonical_json_bytes(archived) == original


@pytest.mark.parametrize("old_values", [[None], []])
async def test_filtered_archive_uses_declared_nullable_type(old_values):
    variants = [{"type": "boolean"}, {"type": "null"}]
    old = await captured({"anyOf": variants}, old_values)
    # A historical writer stamped the input relation before filtering. The
    # selected rows may contain only nulls or may omit all input rows.
    old["items"]["rows"]["columns"]["v"]["type"] = "literal"
    immutable = canonical_json_bytes(old)
    current = await captured({"anyOf": variants[::-1]}, [True])
    service, _ = engine()
    both = await service.execute_prepared(prepare_union(service, old, current))
    assert [r["v"] for r in scalar_datasets(both)["both"]["rows"]] == [
        *old_values,
        True,
    ]
    assert both["items"]["both"]["columns"]["v"]["anyOf"] in (variants, variants[::-1])
    wrong = await captured({"anyOf": [{"type": "string"}, {"type": "null"}]}, ["true"])
    with pytest.raises(ValueError, match="Union field 'v' has incompatible"):
        prepare_union(service, old, wrong)
    assert canonical_json_bytes(old) == immutable
