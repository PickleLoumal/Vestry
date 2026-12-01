"""Financial periods, row coverage and source availability are independent."""

import os
from dataclasses import replace
from decimal import Decimal

import pytest

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import engine
from tests.vql.test_set_analysis_postgres import assert_proof
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.vql import build_domain_engine
from vestry.canonical_json import canonical_json_bytes
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.observation_storage import observation_records

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize(
    "availability,has_more,coverage",
    [("available", True, "partial"), ("partial", False, "complete")],
)
async def test_compositions_keep_relation_status_in_both_operand_orders(
    availability, has_more, coverage
):
    service, _ = engine(n=1)
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        return {
            **await original.execute(parameters),
            "availability": availability,
            "has_more": has_more,
        }

    service.catalog = Catalog(
        [
            original,
            replace(original, view="page", producer="paged_transactions", execute=read),
        ]
    )
    plan = {
        "queries": [
            {"name": "full", "domain": "transaction"},
            {"name": "page", "domain": "transaction", "view": "page"},
        ],
        "unions": [],
        "joins": [],
        "metrics": [],
        "windows": [
            {
                "name": "ranked",
                "source": "page",
                "order_by": [{"field": "amount"}],
                "functions": [{"name": "rank", "op": "rank"}],
            }
        ],
        "outputs": ["ranked"],
    }
    for a, b in (("full", "page"), ("page", "full")):
        plan["unions"].append({"name": f"all_{a}", "sources": [a, b]})
        plan["joins"].append(
            {
                "name": f"both_{a}",
                "left": a,
                "right": b,
                "on": {"transaction_id": "transaction_id"},
                "cardinality": "one_to_one",
            }
        )
        plan["metrics"].append(
            {"name": f"sum_{a}", "expression": f"{a}.amount + {b}.amount"}
        )
        plan["outputs"].extend([f"all_{a}", f"both_{a}", f"sum_{a}"])
    result = await service.execute(plan)
    observations = {o["locator"]: o for o in observation_records(result)}
    for name, table in result["items"].items():
        assert (table["availability"], table["coverage"]) == (availability, coverage), (
            name
        )
        for row in table["rows"]:
            for locator in row["cells"].values():
                assert "period_is_partial" not in observations[locator]["metadata"]


@pytest.mark.parametrize("known,expected", [(False, None), (True, True)])
async def test_unknown_period_and_original_coverage_survive_composition(
    known, expected
):
    service, _ = engine(n=2)
    relation = service.catalog.resolve("transaction")

    async def paged(parameters):
        return {**await relation.execute(parameters), "has_more": True}

    def extract(data):
        first, unknown = relation.extractors[0](data)
        return [
            first.model_copy(update={"metadata": {"period_is_partial": known}}),
            unknown,
        ]

    service.catalog = Catalog([replace(relation, execute=paged, extractors=(extract,))])
    saved = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "total",
                    "source": "t",
                    "aggregates": [
                        {"name": "amount", "op": "sum", "field": "amount"},
                    ],
                }
            ],
            "outputs": ["total"],
        }
    )
    original = canonical_json_bytes(saved)
    result = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [{"name": "copy", "result_id": "v1"}],
                    "metrics": [{"name": "scaled", "expression": "copy.amount * 1"}],
                    "outputs": ["copy", "scaled"],
                }
            ),
            reused={"copy": (saved, "total")},
        )
    )
    assert result["items"]["copy"] == saved["items"]["total"]
    assert canonical_json_bytes(saved) == original
    observations = {o["locator"]: o for o in observation_records(result)}
    for name, field in (("copy", "amount"), ("scaled", "value")):
        table = result["items"][name]
        observation = observations[table["rows"][0]["cells"][field]]
        assert Decimal(observation["numeric_value"]) == 3
        assert observation["metadata"].get("period_is_partial") is expected
        assert table["coverage"] == "partial"
        assert_proof(result, name)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "as_of, partial", [("2026-09-25", True), ("2026-09-30", False)]
)
async def test_cashflow_period_completeness_survives_vql_math(
    card_case, as_of, partial
):
    await write(card_case, [payload(card_case, amount="6.00", date="2026-09-21")])
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    bundle = await engine.execute(
        {
            "queries": [
                {
                    "name": "cf",
                    "domain": "financial",
                    "view": "cashflow",
                    "parameters": {
                        "as_of": as_of,
                        "start_date": "2026-09-01",
                        "end_date": as_of,
                    },
                }
            ],
            "views": [
                {
                    "name": "summary",
                    "source": "cf",
                    "aggregates": [
                        {"name": "total", "op": "sum", "field": "net"},
                        {"name": "available_values", "op": "count", "field": "net"},
                        {"name": "months", "op": "count"},
                    ],
                }
            ],
            "metrics": [{"name": "scaled", "expression": "cf.net * 1"}],
            "outputs": ["cf", "summary", "scaled"],
        }
    )
    observations = {o["locator"]: o for o in observation_records(bundle)}
    for name, field in (("cf", "net"), ("summary", "total"), ("scaled", "value")):
        table = bundle["items"][name]
        observation = observations[table["rows"][0]["cells"][field]]
        assert Decimal(observation["numeric_value"]) == -6
        assert observation["metadata"]["period_is_partial"] is partial
        assert (table["availability"], table["coverage"]) == ("available", "complete")
        assert_proof(bundle, name)
    for field in ("available_values", "months"):
        locator = bundle["items"]["summary"]["rows"][0]["cells"][field]
        assert Decimal(observations[locator]["numeric_value"]) == 1
        assert "period_is_partial" not in observations[locator]["metadata"]


@pytest.mark.parametrize("reverse", [False, True])
async def test_healthy_empty_source_is_available_in_union_and_empty_in_inner_join(
    reverse,
):
    service, _ = engine(n=1)
    original = service.catalog.resolve("transaction")
    original = replace(
        original,
        columns={
            **original.columns,
            "amount": {
                "type": "quantity",
                "unit": "HKD",
                "currency": "HKD",
                "measure": "cash_flow_amount",
            },
        },
    )

    async def empty(parameters):
        return {
            **await original.execute(parameters),
            "items": [],
            "availability": "empty",
        }

    service.catalog = Catalog(
        [
            original,
            replace(original, view="empty", producer="empty_reader", execute=empty),
        ]
    )
    a, b = ("full", "none") if not reverse else ("none", "full")
    result = await service.execute(
        {
            "queries": [
                {"name": "full", "domain": "transaction"},
                {"name": "none", "domain": "transaction", "view": "empty"},
            ],
            "views": [
                {"name": "first", "source": a, "columns": ["amount"]},
                {"name": "second", "source": b, "columns": ["amount"]},
            ],
            "unions": [{"name": "combined", "sources": ["first", "second"]}],
            "joins": [
                {
                    "name": "matched",
                    "how": "inner",
                    "left": a,
                    "right": b,
                    "on": {"transaction_id": "transaction_id"},
                    "cardinality": "one_to_one",
                }
            ],
            "outputs": ["combined", "matched"],
        }
    )
    union = result["items"]["combined"]
    join = result["items"]["matched"]
    assert (union["availability"], union["coverage"], union["row_count"]) == (
        "available",
        "complete",
        1,
    )
    assert (join["availability"], join["coverage"], join["row_count"]) == (
        "empty",
        "complete",
        0,
    )


@pytest.mark.parametrize(
    "left,right,expected",
    [(True, False, True), (False, None, None), (False, False, False)],
)
async def test_distinct_proves_each_witness_and_carries_their_period(
    left, right, expected
):
    service, _ = engine(n=1)
    template = service.catalog.resolve("transaction")

    async def read(parameters):
        raw = await template.execute(parameters)
        raw["items"][0]["description"] = None
        return raw

    def relation(name, period):
        def extract(data):
            (amount,) = template.extractors[0](data)
            return [
                amount.model_copy(
                    update={
                        "metadata": {}
                        if period is None
                        else {"period_is_partial": period}
                    }
                )
            ]

        return replace(
            template, domain=name, producer=name, execute=read, extractors=(extract,)
        )

    service.catalog = Catalog(
        [relation("transaction", left), relation("subscription", right)]
    )
    for a, b in (("transaction", "subscription"), ("subscription", "transaction")):
        bundle = await service.execute(
            {
                "queries": [{"name": n, "domain": n} for n in (a, b)],
                "views": [
                    {
                        "name": "total",
                        "source": "out",
                        "aggregates": [
                            {"name": "value", "op": "sum", "field": "amount"}
                        ],
                    }
                ],
                "unions": [{"name": "out", "sources": [a, b], "distinct": True}],
                "outputs": ["out", "total"],
            }
        )
        observations = {o["locator"]: o for o in observation_records(bundle)}
        for n, field in (("out", "amount"), ("total", "value")):
            (row,) = bundle["items"][n]["rows"]
            obs = observations[row["cells"][field]]
            assert Decimal(obs["numeric_value"]) == 1
            assert obs["metadata"].get("period_is_partial") is expected
        assert_proof(bundle, "total")
        amount_path = bundle["items"]["out"]["rows"][0]["cells"]["amount"]
        inputs = observations[amount_path]["derivation"]["inputs"]
        assert len(inputs) == 2
        assert {
            observations[i["locator"]]["metadata"].get("period_is_partial")
            for i in inputs
        } == {left, right}
        answer = assert_proof(bundle, "out")
        proof = answer.attribution
        # All equal public fields, including literals, retain both source evidence IDs.
        assert len(proof.formulas) == len(bundle["items"]["out"]["columns"])
        assert all(
            f.kind == "distinct_value" and len(set(f.input_evidence_ids)) == 2
            for f in proof.formulas
        )
        from vestry.agents.guardian.agent import GuardianAgent

        guardian = GuardianAgent()
        assert guardian.validate(answer).is_valid
        amount = next(item for item in proof.evidence if item.locator == amount_path)
        altered = amount.model_copy(
            update={
                "metadata": {
                    **amount.metadata,
                    "period_is_partial": expected is not True,
                }
            }
        )
        corrupted = proof.model_copy(
            update={
                "evidence": tuple(
                    altered if item.evidence_id == amount.evidence_id else item
                    for item in proof.evidence
                )
            }
        )
        report = guardian.validate(answer.model_copy(update={"attribution": corrupted}))
        assert "FORMULA_RESULT_MISMATCH" in {issue.code for issue in report.issues}


async def test_reused_distinct_monthly_cashflow_sums_once_with_both_periods(card_case):
    await write(
        card_case,
        [
            payload(card_case, 1, amount="10", date="2026-09-21"),
            payload(card_case, 2, amount="10", date="2026-10-02"),
        ],
    )
    service = build_domain_engine(card_case["transactions"]._market_data_provider)
    months = {
        "closed": ("2026-09-01", "2026-09-30"),
        "mtd": ("2026-10-01", "2026-10-03"),
    }
    saved = await service.execute(
        {
            "queries": [
                {
                    "name": f"raw_{name}",
                    "domain": "financial",
                    "view": "cashflow",
                    "parameters": {"start_date": start, "end_date": end, "as_of": end},
                }
                for name, (start, end) in months.items()
            ],
            "views": [
                {"name": n, "source": f"raw_{n}", "columns": ["net"]} for n in months
            ],
            "unions": [{"name": "both", "sources": list(months), "distinct": True}],
            "outputs": ["both"],
        }
    )
    (row,) = saved["items"]["both"]["rows"]
    records = {o["locator"]: o for o in observation_records(saved)}
    net = records[row["cells"]["net"]]
    operands = [records[ref["locator"]] for ref in net["derivation"]["inputs"]]
    assert [Decimal(item["numeric_value"]) for item in operands] == [-10, -10]
    assert {item["metadata"]["period_is_partial"] for item in operands} == {True, False}

    result_id = saved["items"]["both"]["result_id"]
    program = Program.model_validate(
        {
            "reuse": [{"name": "copied", "result_id": result_id}],
            "views": [
                {
                    "name": "total",
                    "source": "copied",
                    "aggregates": [{"name": "amount", "op": "sum", "field": "net"}],
                }
            ],
            "outputs": ["total"],
        }
    )
    computed = await service.execute_prepared(
        service.prepare(program, reused={"copied": (saved, "both")})
    )
    path = computed["items"]["total"]["rows"][0]["cells"]["amount"]
    total = next(o for o in observation_records(computed) if o["locator"] == path)
    assert Decimal(total["numeric_value"]) == -10
    assert total["metadata"]["period_is_partial"] is True
    answer = assert_proof(computed, "total")
    (distinct,) = (f for f in answer.attribution.formulas if f.kind == "distinct_value")
    assert len(set(distinct.input_evidence_ids)) == 2


@pytest.mark.parametrize("known_first", [False, True])
async def test_distinct_proves_only_the_measure_common_to_all_witnesses(known_first):
    from vestry.agents.guardian.agent import GuardianAgent

    service, _ = engine(n=1)
    original = service.catalog.resolve("transaction")

    def source(domain, measure):
        def extract(data):
            return [
                item.model_copy(update={"measure": measure})
                for item in original.extractors[0](data)
            ]

        return replace(
            original,
            domain=domain,
            producer=domain,
            extractors=(extract,),
            columns={
                **original.columns,
                "amount": {"type": "quantity", "measure": measure},
            },
        )

    service.catalog = Catalog(
        [source("transaction", "cash_flow"), source("account", None)]
    )
    names = ["transaction", "account"] if known_first else ["account", "transaction"]
    bundle = await service.execute(
        {
            "queries": [{"name": name, "domain": name} for name in names],
            "unions": [{"name": "merged", "sources": names, "distinct": True}],
            "outputs": ["merged"],
        }
    )
    (row,) = bundle["items"]["merged"]["rows"]
    answer = assert_proof(bundle, "merged")
    proof = answer.attribution
    evidence = {item.evidence_id: item for item in proof.evidence}
    amount = next(
        item for item in evidence.values() if item.locator == row["cells"]["amount"]
    )
    assert amount.quantity.measure is None
    formula = next(
        f for f in proof.formulas if f.output_evidence_id == amount.evidence_id
    )
    inputs = [evidence[i] for i in formula.input_evidence_ids]
    assert {i.quantity.measure for i in inputs} == {None, "cash_flow"}
    unmeasured = next(i for i in inputs if i.quantity.measure is None)
    guardian = GuardianAgent()
    for target, patch in [
        (amount, {"measure": "cash_flow"}),
        (unmeasured, {"measure": "account_balance"}),
        (unmeasured, {"currency": "USD", "canonical_unit": "USD"}),
    ]:
        changed = target.model_copy(
            update={"quantity": target.quantity.model_copy(update=patch)}
        )
        corrupt = proof.model_copy(
            update={
                "evidence": tuple(
                    changed if i.evidence_id == target.evidence_id else i
                    for i in proof.evidence
                )
            }
        )
        issues = guardian.validate(
            answer.model_copy(update={"attribution": corrupt})
        ).issues
        assert any(
            i.code in {"FORMULA_RESULT_MISMATCH", "FORMULA_EVALUATION_ERROR"}
            for i in issues
        )
