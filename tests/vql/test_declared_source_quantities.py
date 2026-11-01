"""Typed source coordinates survive selection without a parallel field list."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.vql.catalog import Catalog
from vestry.vql.coordinates import field_reference


@pytest.mark.asyncio
async def test_declared_units_bind_raw_values_without_guessing_or_recalculation():
    service, _ = engine(n=1)
    source = service.catalog.resolve("transaction")

    async def read(_arguments):
        return {
            "items": [
                {
                    "transaction_id": "row",
                    "currency": "HKD",
                    "amount": "9007199254740993.123456",
                    "elapsed": 22,
                    "fraction": 0.125,
                    "percentage": 12.5,
                    "identifier": "7486",
                    "unknown": 6,
                    "missing": None,
                }
            ]
        }

    columns = {
        "transaction_id": {"type": "string"},
        "currency": {"type": "string"},
        "amount": {"type": "number", "currency_field": "currency"},
        "elapsed": {"type": "integer", "unit": "day"},
        "fraction": {"type": "number", "unit": "ratio"},
        "percentage": {"type": "number", "unit": "percent"},
        "identifier": {"type": "string"},
        "unknown": {"type": "number"},
        "missing": {"type": "integer", "unit": "day", "nullable": True},
    }
    service.catalog = Catalog(
        [
            replace(
                source,
                execute=read,
                extractors=(),
                columns=columns,
                default_columns=tuple(columns),
            )
        ]
    )
    runtime = NativeRuntime(service)
    result = await runtime.query({"queries": [{"name": "q", "domain": "transaction"}]})
    item = returned_item(result, "q")
    snapshot = runtime.run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    quantities = {
        name: refs.evidence_for_reference(field_reference(item["result_id"], 0, name))
        for name in (
            "amount",
            "elapsed",
            "fraction",
            "percentage",
            "identifier",
            "unknown",
            "missing",
        )
    }
    assert quantities["amount"].quantity.decimal_value == Decimal(
        "9007199254740993.123456"
    )
    assert quantities["amount"].quantity.currency == "HKD"
    assert quantities["elapsed"].quantity.canonical_unit == "day"
    assert quantities["percentage"].quantity.canonical_unit == "percent"
    assert quantities["fraction"].quantity.canonical_unit == "ratio"
    assert quantities["identifier"].quantity is None
    assert (
        quantities["unknown"] is None
    )  # Physical numbers do not imply a financial unit.
    assert quantities["missing"].literal.datatype == "null"
    answer = AnswerAttributor.compile_results(
        references=(item["ref"],), evidence=snapshot
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
        ).status
        == "passed"
    )
