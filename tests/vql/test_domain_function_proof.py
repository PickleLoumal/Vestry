"""Canonical domain functions retain complete inputs through result projection."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from pydantic_core import to_json

from tests.support.vql_database import relational_session
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.validation import validate_attribution
from vestry.ledger import budget_forecast
from vestry.ledger.budget_forecast import FORECAST_OUTPUT_UNITS, budget_scope_forecast
from vestry.ledger.budget_statistics import BudgetStatistics
from vestry.ledger.spending_forecast import SpendingHistoryMonth
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.observation_storage import observation_records
from vestry.vql.results import result_observations


@pytest.mark.parametrize("view", ["categories", "tags"])
@pytest.mark.asyncio
async def test_budget_statistics_remain_verifiable_after_aggregation_and_reuse(
    monkeypatch, view
):
    from tests.support.vql_publication import NativeRuntime, returned_item

    source = {
        "availability": "available",
        "month": "2026-07",
        "period_month_count": 1,
        "currency": "HKD",
        "query_scope": {"ledger_id": "isolated", "as_of": "2026-07-15"},
        view: [
            {
                **(
                    {"category_id": name, "category_name": name}
                    if view == "categories"
                    else {"tag": name}
                ),
                "allocation_stats": BudgetStatistics.calculate(
                    monthly_amounts={
                        f"2026-{month:02d}": Decimal(month * multiplier)
                        for month in range(1, 7)
                    },
                    currency="HKD",
                ),
            }
            for name, multiplier in (("Food", 100), ("Empty", 0))
        ],
    }

    async def read(_):
        return json.loads(to_json(source))

    relation = replace(build_catalog(None).resolve("budget", view), execute=read)
    assert not any("calculation" in name for name in relation.columns)
    native = NativeRuntime(
        DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    )
    first = await native.query(
        {
            "queries": [{"name": "b", "domain": "budget", "view": view}],
            "views": [
                {
                    "name": "stats",
                    "source": "b",
                    "columns": [
                        f"allocation_stats.{field}"
                        for field in BudgetStatistics.output_units
                    ],
                },
                {
                    "name": "combined",
                    "source": "b",
                    "aggregates": [
                        {
                            "name": "monthly",
                            "op": "sum",
                            "field": "allocation_stats.mean_amount",
                        }
                    ],
                },
            ],
            "outputs": ["stats", "combined"],
        }
    )
    second = await native.query(
        {
            "reuse": [
                {
                    "name": "prior",
                    "result_id": returned_item(first, "combined")["result_id"],
                }
            ],
            "metrics": [{"name": "double", "expression": "prior.monthly * 2"}],
        }
    )
    calculate = BudgetStatistics.calculate
    calls = []

    def measured(**arguments):
        calls.append(arguments)
        return calculate(**arguments)

    monkeypatch.setattr(BudgetStatistics, "calculate", measured)
    answer = AnswerAttributor.compile_results(
        references=(
            returned_item(first, "stats")["ref"],
            returned_item(second, "double")["ref"],
        ),
        evidence=native.run.freeze(),
    )
    verification = verify_answer_snapshot(
        answer,
        interaction_id=native.run.run_id,
        source_snapshots=tuple(native.proofs),
    )
    assert verification.status == "passed", verification
    assert len(calls) == 2  # One invocation per captured category/tag population.
    amount = returned_item(second, "double")["rows"][0]["value"]
    assert Decimal(amount["value"]) == 700
    assert returned_item(second, "double")["columns"]["value"]["per_unit"] == "month"


@pytest.mark.asyncio
@pytest.mark.parametrize("history_count", [0, 2, 3, 4, 5, 6])
@pytest.mark.parametrize("view", ["default", "categories", "tags"])
async def test_budget_projection_replays_one_invocation_after_serialization(
    monkeypatch, history_count, view
):
    history = [
        SpendingHistoryMonth(
            month_start=date(2026, month, 1),
            daily_total_spend=tuple(
                Decimal(20 + month * 3) if day < 15 else Decimal(150 + month * 7)
                for day in range(30)
            ),
            daily_fixed_spend=tuple(Decimal(5) for _ in range(30)),
        )
        for month in range(1, history_count + 1)
    ]
    pace = budget_scope_forecast(
        period_start=date(2026, 7, 1),
        period_end=date(2026, 7, 31),
        as_of_date=date(2026, 7, 15),
        currency="HKD",
        allocated=Decimal(5000),
        components=[
            {
                "daily_spend": [Decimal(160)] * 15,
                "daily_recurring_spend": [Decimal(10)] * 15,
                "history": history,
                "commitments": [],
            }
        ],
    )
    source = {
        "availability": "available",
        "month": "2026-07",
        "period_month_count": 1,
        "currency": "HKD",
        "total_amount": 5000,
        "spent": 2400,
        "forecast": pace,
        "query_scope": {"ledger_id": "isolated", "as_of": "2026-07-15"},
    }
    source.update(scope_payload_with_fingerprint(source["query_scope"]))
    if view != "default":
        source.pop("forecast")
        source[view] = [
            {
                **(
                    {"category_id": "scope", "category_name": "Scope"}
                    if view == "categories"
                    else {"tag": "scope"}
                ),
                "forecast": pace,
            }
        ]

    async def read(_parameters):
        return json.loads(to_json(source))

    relation = replace(build_catalog(None).resolve("budget", view), execute=read)
    assert not any("calculation" in field for field in relation.columns)
    engine = DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    canonical = {
        "spent": "spent", "actual_pct": "utilization_pct",
        "even_daily_amount": "period_daily_budget_amount", "daily_budget_amount": "daily_budget_amount",
    }
    fields = [canonical.get(field, "forecast." + field) for field in FORECAST_OUTPUT_UNITS]
    bundle = await engine.execute(
        {
            "queries": [
                {
                    "name": "budget",
                    "domain": "budget",
                    "view": view,
                    "parameters": {"month": "2026-07"},
                }
            ],
            "views": [{"name": "forecast", "source": "budget", "columns": fields}],
            "outputs": ["forecast"],
        }
    )
    bundle = json.loads(json.dumps(bundle))
    snapshot, projected = materialize(bundle)
    calls = []
    calculate = budget_forecast.budget_scope_forecast

    def measured(**arguments):
        calls.append(arguments)
        return calculate(**arguments)

    monkeypatch.setattr(budget_forecast, "budget_scope_forecast", measured)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["forecast"]["ref"],),
        evidence=snapshot,
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert len(calls) == 1
    assert not [issue for issue in report.issues if issue.severity == "error"], report
    assert len(calls[0]["components"][0]["history"]) == history_count
    attached = materialize_tool_evidence(
        "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
    )
    proof = ToolResultSnapshot.from_content(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        arguments={},
        content=attached.source,
    )
    verification = verify_answer_snapshot(
        answer,
        interaction_id="vql-test",
        source_snapshots=(proof,),
    )
    assert verification.status == "passed", [
        check.model_dump()
        for item in verification.evidence
        for check in item.checks
        if check.status in {"failed", "unverifiable"}
    ]
    # One independent invocation per verification, not one per selected output.
    assert len(calls) == 2
    assert len({o["locator"] for o in observation_records(bundle)}) == len(
        observation_records(bundle)
    )
    assert len(snapshot.formulas) == len(fields)
    assert (
        sum(o.get("structured") is not None for o in observation_records(bundle)) == 1
    )
    assert {len(f.input_evidence_ids) for f in snapshot.formulas} == {1}

    if history_count == 6:
        # A numerically equal amount in the wrong currency must not replay.
        forecast = next(
            item
            for item in answer.attribution.evidence
            if item.quantity is not None
            and item.evidence_id
            == next(
                f.output_evidence_id
                for f in answer.attribution.formulas
                if f.output_path == "projected_month_end_amount"
            )
        )
        altered = forecast.model_copy(
            update={
                "quantity": forecast.quantity.model_copy(
                    update={
                        "currency": "USD",
                        "canonical_unit": "USD",
                    }
                ),
            }
        )
        report = validate_attribution(
            document=answer.document,
            attribution=answer.attribution.model_copy(
                update={
                    "evidence": tuple(
                        altered if item.evidence_id == altered.evidence_id else item
                        for item in answer.attribution.evidence
                    ),
                }
            ),
        )
        assert any(issue.code == "FORMULA_RESULT_MISMATCH" for issue in report.issues)

        # The collection is source data, not an unverified opaque JSON string.
        captured = next(item for item in answer.attribution.evidence if item.structured)
        altered_inputs = json.loads(json.dumps(captured.structured))
        altered_inputs["arguments"]["spent"] = "99999"
        altered = captured.model_copy(update={"structured": altered_inputs})
        tampered_answer = answer.model_copy(
            update={
                "attribution": answer.attribution.model_copy(
                    update={
                        "evidence": tuple(
                            altered if item.evidence_id == altered.evidence_id else item
                            for item in answer.attribution.evidence
                        ),
                    }
                ),
            }
        )
        verification = verify_answer_snapshot(
            tampered_answer,
            interaction_id="vql-test",
            source_snapshots=(proof,),
        )
        assert verification.status == "failed"
