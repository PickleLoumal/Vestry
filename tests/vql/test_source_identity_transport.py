"""Source identity travels with native values, including equal-value collisions."""

from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.catalog import Catalog, Relation
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.parameters import Parameters
from vestry.vql.sdk.ledger_client import _decode_result, scalar


def collision_runtime():
    dimensions = [
        ("Bank A", "2026-09", "HKD", "actual"),
        ("Bank B", "2026-09", "HKD", "actual"),
        ("Bank A", "2026-10", "HKD", "actual"),
        ("Bank A", "2026-09", "USD", "actual"),
        ("Bank A", "2026-09", "HKD", "forecast"),
    ]

    async def read(_):
        return {
            "items": [
                {
                    "id": str(i),
                    "account": account,
                    "period": period,
                    "currency": currency,
                    "basis": basis,
                    "amount": "100.00",
                }
                for i, (account, period, currency, basis) in enumerate(dimensions)
            ],
            "query_scope": {"ledger_id": "collision-fixture"},
        }

    def observations(data):
        return [
            EvidenceObservation(
                source="ledger",
                kind="metric",
                label="Account balance",
                display_value=f"100.00 {r['currency']}",
                numeric_value=Decimal("100.00"),
                unit=r["currency"],
                currency=r["currency"],
                measure="account_balance",
                entity_scope=r["account"],
                temporal_scope=r["period"],
                scenario_id="forecast" if r["basis"] == "forecast" else None,
                metadata={"account_name": r["account"], "accounting_basis": r["basis"]},
                locator=f"items.{i}.amount",
            )
            for i, r in enumerate(data["items"])
        ]

    relation = Relation(
        domain="account",
        view="default",
        producer="account-collision-fixture",
        parameters=Parameters,
        execute=read,
        extractors=(observations,),
        rows="items",
        keys=("id",),
        meaning="Account balance collision fixture",
        columns={
            name: {"type": "quantity" if name == "amount" else "string"}
            for name in ("id", "account", "period", "currency", "basis", "amount")
        },
        default_columns=("account", "period", "currency", "basis", "amount"),
    )
    return NativeRuntime(
        DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    )


@pytest.mark.asyncio
async def test_equal_numbers_keep_their_entity_period_currency_and_basis():
    native = collision_runtime()
    publication = await native.query(
        {"queries": [{"name": "accounts", "domain": "account"}]}
    )
    table = _decode_result(publication.result)["items"]["accounts"]
    rows = table["rows"]
    text = "\n\n".join(
        f"{r['account']}, {r['period']}, {r['basis']}: {r['amount']}" for r in rows
    )
    answer = AnswerAttributor.compile(raw_markdown=text, evidence=native.run.freeze())
    bound_values = {
        binding.evidence_id
        for edge in answer.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    }
    index = native.run.reference_index()
    assert bound_values == {
        index.evidence_for_reference(row[field].ref).evidence_id
        for row in rows
        for field in ("account", "period", "basis", "amount")
    }
    retained = {e.evidence_id: e for e in answer.attribution.evidence}
    values = {
        identity for identity in bound_values if retained[identity].quantity is not None
    }
    literals = bound_values - values
    assert len(literals) == 15
    assert all(retained[identity].literal is not None for identity in literals)
    assert values == {
        index.evidence_for_reference(r["amount"].ref).evidence_id for r in rows
    }
    assert len(values) == 5
    retained = {e.evidence_id: e for e in answer.attribution.evidence}
    assert {
        (
            retained[e].quantity.entity_scope,
            retained[e].quantity.temporal_scope,
            retained[e].quantity.currency,
            retained[e].metadata["accounting_basis"],
        )
        for e in values
    } == {
        ("Bank A", "2026-09", "HKD", "actual"),
        ("Bank B", "2026-09", "HKD", "actual"),
        ("Bank A", "2026-10", "HKD", "actual"),
        ("Bank A", "2026-09", "USD", "actual"),
        ("Bank A", "2026-09", "HKD", "forecast"),
    }
    bare = AnswerAttributor.compile(
        raw_markdown="余额100.00。", evidence=native.run.freeze()
    )
    assert not bare.attribution.edges


@pytest.mark.asyncio
async def test_equal_sum_and_average_keep_different_calculation_identities():
    native = collision_runtime()
    publication = await native.query(
        {
            "queries": [{"name": "a", "domain": "account"}],
            "views": [
                {
                    "name": "chosen",
                    "source": "a",
                    "where": [{"field": "id", "op": "eq", "value": "0"}],
                    "aggregates": [
                        {"name": "total", "op": "sum", "field": "amount"},
                        {"name": "average", "op": "mean", "field": "amount"},
                    ],
                }
            ],
            "outputs": ["chosen"],
        }
    )
    table = _decode_result(publication.result)["items"]["chosen"]
    total, average = scalar(table, "total"), scalar(table, "average")
    assert total.value == average.value == 100
    assert total.ref != average.ref
    answer = AnswerAttributor.compile(
        raw_markdown=f"合计{total},平均{average}。", evidence=native.run.freeze()
    )
    index = native.run.reference_index()
    assert index.evidence_for_reference(total.ref).quantity.aggregation == "sum"
    assert index.evidence_for_reference(average.ref).quantity.aggregation == "mean"
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed"


@pytest.mark.asyncio
async def test_large_calculation_keeps_all_inputs_without_sending_a_candidate_corpus():
    from tests.vql.test_domain_protocol import engine

    native = NativeRuntime(engine(n=2000)[0])
    publication = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [{"name": "total", "expression": "sum(tx.amount)"}],
            "outputs": ["total"],
        }
    )
    table = _decode_result(publication.result)["items"]["total"]
    amount = scalar(table, "value")
    text = f"总支出为{amount}。解释、风险判断和建议均保留。"
    answer = AnswerAttributor.compile(raw_markdown=text, evidence=native.run.freeze())
    identity = (
        native.run.reference_index().evidence_for_reference(amount.ref).evidence_id
    )
    formula = next(
        f for f in answer.attribution.formulas if f.output_evidence_id == identity
    )
    assert len(formula.input_evidence_ids) == 2000
    assert set(formula.input_evidence_ids) <= {
        e.evidence_id for e in answer.attribution.evidence
    }
    assert "解释、风险判断和建议均保留。" in answer.document.plain_text
    checked = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert checked.status == "passed"
