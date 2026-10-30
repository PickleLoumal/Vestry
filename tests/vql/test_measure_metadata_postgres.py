"""Financial metadata remains stable through native SQL expression composition."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_publication import returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.vql.catalog import Catalog


@pytest.mark.asyncio
async def test_business_qualifiers_survive_scalar_column_and_window_arithmetic():
    from tests.support.vql_publication import NativeRuntime
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.vql.coordinates import field_reference

    service, _ = engine(n=3)
    base = service.catalog.resolve("transaction")

    def extract(data):
        return [
            item.model_copy(
                update={
                    "metadata": {
                        "include_account_balance": i == 1,
                        "carry_forward_disabled": i != 1,
                        "is_confirmed": False,
                        "payment_attribution_basis": "posting_date",
                    }
                }
            )
            for i, item in enumerate(base.extractors[0](data))
        ]

    service.catalog = Catalog([replace(base, extractors=(extract,))])
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "one",
                    "source": "tx",
                    "where": [{"field": "transaction_id", "value": "t0"}],
                }
            ],
            "metrics": [
                {"name": "rounded", "expression": "round(one.amount, 0)"},
                {"name": "twice", "expression": "sum(tx.amount * 2)"},
                {"name": "nested", "expression": "round(twice.value, 0)"},
            ],
            "windows": [
                {
                    "name": "running",
                    "source": "tx",
                    "order_by": [{"field": "transaction_id"}],
                    "functions": [
                        {"name": "total", "op": "sum", "field": "amount"},
                        {"name": "average", "op": "mean", "field": "amount"},
                    ],
                }
            ],
            "outputs": ["rounded", "twice", "nested", "running"],
        }
    )
    snapshot = runtime.run.freeze()
    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)

    def observation(name, row=0, field="value"):
        return index.evidence_for_reference(
            field_reference(result.bundle["items"][name]["result_id"], row, field)
        )

    rounded = observation("rounded")
    assert rounded.quantity.decimal_value == 1
    assert rounded.metadata["member_dimensions"] == {
        "include_account_balance": [False],
        "carry_forward_disabled": [True],
        "is_confirmed": [False],
        "payment_attribution_basis": ["posting_date"],
    }
    for item, amount, includes_count in (
        (observation("twice"), 12, False),
        (observation("nested"), 12, False),
        (observation("running", 2, "total"), 6, False),
        (observation("running", 2, "average"), 2, True),
    ):
        assert item.quantity.decimal_value == amount
        dimensions = item.metadata["member_dimensions"]
        # Window means also depend on a record count, which has no account or
        # payment classification. Its absence must remain explicit, not copied
        # from the numerator or silently removed.
        absent = {None} if includes_count else set()
        assert set(dimensions["include_account_balance"]) == {False, True} | absent
        assert set(dimensions["carry_forward_disabled"]) == {False, True} | absent
        assert set(dimensions["is_confirmed"]) == {False} | absent
        assert set(dimensions["payment_attribution_basis"]) == {"posting_date"} | absent
    answer = AnswerAttributor.compile_results(
        references=tuple(
            returned_item(result, name)["ref"] for name in result.bundle["outputs"]
        ),
        evidence=snapshot,
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
        ).status
        == "passed"
    )


@pytest.mark.asyncio
async def test_mixed_measures_stay_unknown_across_sql_and_named_intermediates():
    from tests.support.vql_publication import NativeRuntime
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.vql.coordinates import field_reference

    service, reads = engine(n=1)
    base = service.catalog.resolve("transaction")
    measures = {"a": "assets", "b": "liabilities", "c": "settlement_remaining_due"}

    def relation(name, measure):
        def extract(data):
            return [
                item.model_copy(update={"measure": measure})
                if item.kind == "metric"
                else item
                for item in base.extractors[0](data)
            ]

        return replace(
            base,
            view=name,
            producer=f"measured.{name}",
            extractors=(extract,),
            columns={
                **base.columns,
                "amount": {**base.columns["amount"], "measure": measure},
            },
        )

    service.catalog = Catalog(
        [relation(name, measure) for name, measure in measures.items()]
    )
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [
                {"name": name, "domain": "transaction", "view": name}
                for name in measures
            ],
            "metrics": [
                {"name": "left", "expression": "(a.amount-b.amount)-c.amount"},
                {"name": "right", "expression": "a.amount-(b.amount+c.amount)"},
                {"name": "subtotal", "expression": "a.amount-b.amount"},
                {"name": "named", "expression": "subtotal.value-c.amount"},
            ],
            "outputs": [*measures, "left", "right", "named"],
        }
    )
    snapshot = runtime.run.freeze()
    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    tables = {name: result.bundle["items"][name] for name in result.bundle["outputs"]}
    for name in ("left", "right", "named"):
        item = index.evidence_for_reference(
            field_reference(tables[name]["result_id"], 0, "value")
        )
        assert item.quantity.decimal_value == Decimal(-1)
        assert item.quantity.currency == "HKD"
        assert item.quantity.measure is None
    for name, measure in measures.items():
        item = index.evidence_for_reference(
            field_reference(tables[name]["result_id"], 0, "amount")
        )
        assert item.quantity.measure == measure
    assert len(reads) == 3
    answer = AnswerAttributor.compile_results(
        references=tuple(returned_item(result, name)["ref"] for name in tables),
        evidence=snapshot,
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
        ).status
        == "passed"
    )
