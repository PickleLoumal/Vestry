"""A projected alias retains the original source field and record identity."""

from dataclasses import replace

import pytest

from tests.support.vql_projection import inspect_publication
from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.query_session import QuerySession, query_session_scope
from vestry.vql.catalog import Catalog, ParentColumn
from vestry.vql.coordinates import field_reference


@pytest.mark.asyncio
@pytest.mark.parametrize("first_view", ["default", "children"])
@pytest.mark.parametrize(
    "combined_order", [("default", "children"), ("children", "default")]
)
async def test_parent_field_alias_keeps_one_identity_across_calls(
    first_view, combined_order
):
    service, calls = engine(n=2)
    source = service.catalog.resolve("transaction")

    async def read(arguments):
        data = await source.execute(arguments)
        for row in data["items"]:
            row["observed_at"] = "2026-10-17T01:00:00Z"
            row["children"] = [{"id": "one"}, {"id": "two"}]
        return data

    timestamp = {"type": "string", "format": "date-time"}
    parent = replace(
        source,
        execute=read,
        columns={**source.columns, "observed_at": timestamp},
    )
    child = replace(
        source,
        view="children",
        execute=read,
        rows="items.*.children",
        keys=("id",),
        columns={
            "id": {"type": "string"},
            "parent_id": {"type": "string"},
            "parent_time": timestamp,
        },
        parents=(
            ParentColumn(
                name="parent_id",
                rows="items.*",
                field="transaction_id",
                schema={"type": "string"},
            ),
            ParentColumn(
                name="parent_time",
                rows="items.*",
                field="observed_at",
                schema=timestamp,
                key=False,
            ),
        ),
        default_columns=("id", "parent_id", "parent_time"),
    )
    service.catalog = Catalog([parent, child])
    runtime = NativeRuntime(service)
    with query_session_scope(QuerySession(), "ledger"):
        first = await runtime.query(
            {
                "queries": [
                    {"name": "initial", "domain": "transaction", "view": first_view}
                ]
            }
        )
        combined = await runtime.query(
            {
                "queries": [
                    {"name": view, "domain": "transaction", "view": view}
                    for view in combined_order
                ]
            }
        )
    assert len(calls) == 1
    tables = inspect_publication(combined)["items"]
    refs = ModelEvidenceReferenceIndex.from_snapshot(runtime.run.freeze())
    for index, row in enumerate(tables["default"]["rows"]):
        for original, alias in (
            ("transaction_id", "parent_id"),
            ("observed_at", "parent_time"),
        ):
            for nested in tables["children"]["rows"][2 * index : 2 * index + 2]:
                assert row[original]["ref"] == nested[alias]["ref"]
            evidence = refs.evidence_for_reference(row[original]["ref"])
            assert evidence.literal.semantic_key.field_id == original
            assert evidence.literal.semantic_key.entity_id.endswith(f":items.{index}")
            if original == "observed_at":
                assert evidence.literal.datatype == "datetime"
                assert row[original]["value"] == "2026-10-17T01:00:00+00:00"
    for table in [inspect_publication(first)["items"]["initial"], *tables.values()]:
        for ordinal, row in enumerate(table["rows"]):
            for field, cell in row.items():
                assert refs.evidence_for_reference(
                    cell["ref"]
                ) == refs.evidence_for_reference(
                    field_reference(table["result_id"], ordinal, field)
                )
    answer = AnswerAttributor.compile_results(
        references=tuple(table["ref"] for table in tables.values()),
        evidence=runtime.run.freeze(),
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
        ).status
        == "passed"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("nullable", [False, True])
async def test_row_alias_and_scalar_projection_retain_the_same_source(nullable):
    from tests.support.vql_publication import returned_item
    from tests.vql.test_null_values import nullable_engine

    service = (
        nullable_engine() if nullable else engine(n=3, currencies=["HKD", "USD"])[0]
    )
    runtime = NativeRuntime(service)
    published = await runtime.query(
        {
            "queries": [{"name": "source", "domain": "transaction"}],
            "views": [
                {
                    "name": "aliases",
                    "source": "source",
                    "derive": [
                        {"name": "renamed", "op": "expression", "expression": "amount"},
                        {
                            "name": "again",
                            "op": "expression",
                            "expression": "(renamed)",
                        },
                    ],
                    "columns": ["transaction_id", "amount", "renamed", "again"],
                },
                {
                    "name": "one",
                    "source": "aliases",
                    "where": [
                        {
                            "field": "transaction_id",
                            "op": "eq",
                            "value": "zero" if nullable else "t0",
                        }
                    ],
                },
            ],
            "metrics": [{"name": "scalar", "expression": "(one.again)"}],
            "outputs": ["aliases", "scalar"],
        }
    )
    aliases = returned_item(published, "aliases")
    for row in aliases["rows"]:
        assert row["amount"] == row["renamed"] == row["again"]
    original = next(
        row["amount"]
        for row in aliases["rows"]
        if row["transaction_id"]["value"] == ("zero" if nullable else "t0")
    )
    assert returned_item(published, "scalar")["rows"][0]["value"] == original
    assert not runtime.bundles[-1].get("derived")
    index = runtime.run.reference_index()
    assert all(
        index.evidence_for_reference(row["again"]["ref"]).source != "calc"
        for row in aliases["rows"]
        if row["again"]["ref"] is not None
    )
    answer = AnswerAttributor.compile_results(
        references=(aliases["ref"], returned_item(published, "scalar")["ref"]),
        evidence=runtime.run.freeze(),
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
        ).status
        == "passed"
    )
