"""JSON null remains a source value through relational and answer execution."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import (
    engine,
    inspect_cell,
    materialize,
    restored_rows,
)
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributionRunSnapshot, CanonicalLiteral
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import EvidenceObservation, source_value_matches
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program, validate_bundle
from vestry.vql.observation_storage import observation_records
from vestry.vql.results import result_observations


def nullable_engine():
    service, _ = engine()
    original = service.catalog.resolve("transaction")

    async def read(_):
        return {
            "items": [
                {"transaction_id": "null", "amount": None, "plan": None},
                {"transaction_id": "zero", "amount": "0", "plan": {"end": None}},
                {"transaction_id": "missing"},
                {"transaction_id": "text", "note": "null"},
            ],
            "query_scope": {"ledger_id": "L1"},
        }

    def extract(data):
        return [
            EvidenceObservation(
                source="ledger",
                kind="observation",
                label="Amount",
                display_value=f"{row['amount']} HKD",
                numeric_value=Decimal(row["amount"]),
                unit="currency",
                currency="HKD",
                locator=f"items.{i}.amount",
            )
            for i, row in enumerate(data["items"])
            if row.get("amount") is not None
        ]

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=read,
                extractors=(extract,),
                columns={
                    "transaction_id": {"type": "string"},
                    "amount": {"type": "quantity", "nullable": True},
                    "plan.end": {"type": "string", "nullable": True},
                    "note": {"type": "string", "nullable": True},
                },
                default_columns=("transaction_id", "amount", "plan.end", "note"),
            )
        ]
    )
    return service


@pytest.mark.asyncio
async def test_null_zero_missing_and_literal_null_are_distinct_with_replay():
    program = {
        "queries": [{"name": "rows", "domain": "transaction"}],
        "outputs": ["rows"],
    }
    bundle = validate_bundle(await nullable_engine().execute(program))
    snapshot, model = materialize(bundle)
    null, zero, missing, text = restored_rows(model, "rows")
    assert inspect_cell(null["amount"]) is None
    assert null["amount"]["datatype"] == "null"
    assert null["amount"]["ref"].startswith("v")
    assert "citation_marker" not in null["amount"]
    assert model["items"]["rows"]["rows"][1]["amount"] == "0"
    from vestry.attribution.references import ModelEvidenceReferenceIndex

    assert (
        ModelEvidenceReferenceIndex.from_snapshot(
            snapshot
        ).display_for_authoring_reference(zero["amount"]["ref"])
        == "0 HKD"
    )
    assert missing["amount"] == {"state": "unavailable"}
    assert inspect_cell(text["note"]) == "null"
    assert text["note"]["datatype"] == "string"
    # A null parent is cited at the parent, never at a nonexistent child.
    assert bundle["items"]["rows"]["rows"][0]["cells"]["plan.end"].endswith(
        "items.0.plan"
    )
    values = scalar_datasets(bundle)["rows"]["rows"]
    assert values[0]["amount"] is values[0]["plan.end"] is None
    assert values[1]["amount"] == "0"
    assert "amount" not in values[2]
    assert values[3]["note"] == "null"
    restored = AttributionRunSnapshot.model_validate_json(snapshot.model_dump_json())
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["rows"]["ref"],), evidence=restored
    )
    proof = ToolResultSnapshot.capture(
        interaction_id=snapshot.run_id,
        user_id="test",
        session_id=snapshot.session_id,
        run_id=snapshot.run_id,
        call_id="query",
        tool_name="vql",
        arguments=program,
        payload=materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
        ledger_id="L1",
    )
    audit = verify_answer_snapshot(
        answer, interaction_id=snapshot.run_id, source_snapshots=(proof,)
    )
    assert audit.status == "passed", audit.model_dump()
    null_evidence = next(
        e for e in restored.evidence if e.literal and e.literal.datatype == "null"
    )
    assert source_value_matches(None, null_evidence)
    for replacement in ("null", "None", "", 0, False):
        assert not source_value_matches(replacement, null_evidence)
    with pytest.raises(ValueError, match="null literal"):
        CanonicalLiteral.model_validate(
            {**null_evidence.literal.model_dump(), "lexical_value": "None"}
        )


@pytest.mark.asyncio
async def test_null_provenance_survives_filter_join_aggregate_and_reuse():
    service = nullable_engine()
    bundle = await service.execute(
        {
            "queries": [{"name": "raw", "domain": "transaction"}],
            "views": [
                {
                    "name": "empty_amounts",
                    "source": "raw",
                    "columns": ["transaction_id", "amount", "plan.end"],
                    "where": [{"field": "amount", "op": "is_null"}],
                },
                {
                    "name": "total",
                    "source": "raw",
                    "aggregates": [
                        {"name": "sum", "field": "amount", "op": "sum"},
                        {"name": "values", "field": "amount", "op": "count"},
                        {"name": "rows", "op": "count"},
                    ],
                },
            ],
            "outputs": ["raw", "empty_amounts", "total"],
        }
    )
    values = scalar_datasets(bundle)
    assert [
        {name: Decimal(value) for name, value in row.items()}
        for row in values["total"]["rows"]
    ] == [{"sum": Decimal(0), "values": Decimal(1), "rows": Decimal(4)}]
    total = bundle["items"]["total"]
    assert total["coverage"] == "complete"
    amount = next(
        o
        for o in observation_records(bundle)
        if o["locator"] == total["rows"][0]["cells"]["sum"]
    )
    assert amount["metadata"]["member_count"] == 4
    assert amount["metadata"]["contributing_count"] == 1
    assert "period_is_partial" not in amount["metadata"]
    assert len(values["empty_amounts"]["rows"]) == 3
    copied = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [{"name": "saved", "result_id": "v1"}],
                    "joins": [
                        {
                            "name": "joined",
                            "left": "saved",
                            "right": "saved",
                            "on": {"transaction_id": "transaction_id"},
                            "cardinality": "one_to_one",
                        }
                    ],
                    "outputs": ["joined"],
                }
            ),
            reused={"saved": (bundle, "empty_amounts")},
        )
    )
    snapshot, model = materialize(copied)
    row = restored_rows(model, "joined")[0]
    assert inspect_cell(row["left.amount"]) is None
    assert inspect_cell(row["right.plan.end"]) is None
    assert copied["reads"] == {"executed": 0, "reused": 0}
    assert any(e.literal and e.literal.datatype == "null" for e in snapshot.evidence)
