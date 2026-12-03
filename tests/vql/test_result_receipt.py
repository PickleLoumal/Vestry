"""Native data stays complete; model receipts carry handles without echoing it."""

from dataclasses import replace

import pytest

from tests.support.vql_projection import inspect_publication
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine, extractor
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.vql.catalog import Catalog


@pytest.mark.asyncio
@pytest.mark.parametrize("cadence", [None, "month", "year", "day", "USD"])
async def test_code_retains_quantity_identity_without_scalar_receipt_echo(cadence):
    service, _ = engine(n=1)

    def source_observations(data):
        return [
            item.model_copy(
                update={
                    "per_unit": cadence,
                    "measure": "fx_rate" if cadence == "USD" else item.measure,
                    "temporal_scope": "2026-10-17",
                }
            )
            for item in extractor(data)
        ]

    service.catalog = Catalog(
        [
            replace(
                service.catalog.resolve("transaction"),
                extractors=(source_observations,),
            )
        ]
    )
    runtime = NativeRuntime(service)
    published = await runtime.query(
        {"queries": [{"name": "quantity", "domain": "transaction"}]}
    )
    code_table = inspect_publication(published)["items"]["quantity"]
    model_table = returned_item(published, "quantity")
    assert published.result["items"]["quantity"] == model_table
    assert "rows" not in published.receipt["result"]["items"]["quantity"]
    assert {
        key: value
        for key, value in model_table.items()
        if key
        not in {
            "rows",
            "columns",
            "evidence",
            "row_evidence",
            "cell_evidence",
            "relation",
            "row_count",
            "answer_token",
        }
    } == {
        key: value
        for key, value in code_table.items()
        if key
        not in {
            "rows",
            "columns",
            "evidence",
            "row_evidence",
            "cell_evidence",
            "answer_token",
            "row_count",
        }
    }
    assert model_table["columns"] == code_table["columns"]
    assert len(model_table["rows"]) == int(model_table["row_count"]["value"])

    column = code_table["columns"]["amount"]
    assert column["currency"] == "HKD"
    assert column["per_unit"] == cadence
    cell = code_table["rows"][0]["amount"]
    source = ModelEvidenceReferenceIndex.from_snapshot(
        runtime.run.freeze()
    ).evidence_for_reference(cell["ref"])
    assert source.quantity.currency == column["currency"]
    assert source.quantity.per_unit == column["per_unit"]
    assert source.quantity.measure == column["measure"]
    assert str(source.quantity.decimal_value) == cell["value"]


@pytest.mark.asyncio
async def test_small_activity_with_complete_code_data_and_evidence(monkeypatch):
    from vestry.query_session import QuerySession, query_session_scope

    schemas = []
    receipt_bytes = []
    for count in (2, 2000):
        service, reads = engine(n=count)
        runtime = NativeRuntime(service)
        program = {"queries": [{"name": "transactions", "domain": "transaction"}]}
        with query_session_scope(QuerySession(), "ledger"):
            first = await runtime.query(program)
            again = await runtime.query(program)
        assert len(reads) == 1
        with monkeypatch.context() as receipt:
            receipt.setattr(
                "vestry.vql.results.observation_records",
                lambda *_args, **_kwargs: pytest.fail(
                    "Activity decoded the stored row observations"
                ),
            )
            activity = first.receipt["result"]
        table = inspect_publication(first)["items"]["transactions"]
        manifest = returned_item(first, "transactions")
        assert manifest["columns"] == table["columns"]
        assert len(manifest["rows"]) == count
        import json

        from vestry.vql.activity import project_result_activity

        assert activity == project_result_activity(first.result)
        brief = activity["items"]["transactions"]
        assert list(brief["columns"]) == list(table["columns"])
        assert first.receipt["proof_refs"]
        receipt_bytes.append(len(json.dumps(first.receipt)))
        assert "rows" not in brief
        assert len(json.dumps(activity)) < 5000
        assert int(manifest["row_count"]["value"]) == count
        schemas.append(table["columns"])

        repeated = returned_item(again, "transactions")
        assert repeated["ref"] == manifest["ref"]
        assert repeated["columns"] == manifest["columns"]
        references = ModelEvidenceReferenceIndex.from_snapshot(runtime.run.freeze())
        for row in table["rows"]:
            for cell in row.values():
                assert references.evidence_for_reference(cell["ref"]) is not None
    assert schemas[0] == schemas[1]
    # Row-count digits may differ; rows and field contexts must not be copied.
    assert abs(receipt_bytes[1] - receipt_bytes[0]) < 32
