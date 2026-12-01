import json
from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine as transaction_engine
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql import build_catalog
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.attribution.source_locator import resolve_source_locator_context
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program, validate_bundle
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.observation_storage import observation_records
from vestry.vql.results import result_observations


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["income", "expense"])
@pytest.mark.parametrize(
    "start,end",
    [(None, "2026-10-17"), ("2026-01-01", None), (None, None)],
)
async def test_unbounded_flow_period_survives_native_query_and_source_replay(
    flow, start, end
):
    from tests.vql.test_native_projection import project_source

    collection = "sources" if flow == "income" else "categories"
    view = "income_categories" if flow == "income" else "expense_categories"
    payload = {
        "reporting_currency": "HKD",
        "query_scope": scope_payload_with_fingerprint(
            {
                "ledger_id": "L1",
                "reporting_currency": "HKD",
                "start_date": start,
                "end_date": end,
            }
        ),
        f"{flow}_breakdown": {
            "currency": "HKD",
            "period": "all_time",
            "start_date": start,
            "end_date": end,
            f"total_{flow}": "12.5",
            collection: [
                {
                    "category_id": "food",
                    "name": "Food",
                    "path": "Food",
                    "amount": "12.5",
                    "percentage": "100",
                }
            ],
        },
    }
    bundle, snapshot, _ = await project_source("financial", [view], payload)
    values = [
        e
        for e in snapshot.evidence
        if e.label in {f"{flow.title()}: Food", f"{flow.title()} Share: Food"}
    ]
    assert len(values) == 2
    for value in values:
        assert value.metadata["period_start_date"] == start
        assert value.metadata["period_end_date"] == end
        assert value.quantity.temporal_scope == f"{start or '..'}/{end or '..'}"
    answer = AnswerAttributor.compile_results(
        references=(scalar_datasets(bundle)[view]["ref"],),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    replay = verify_answer_snapshot(
        answer,
        interaction_id="vql-test",
        source_snapshots=(proof,),
    )
    assert replay.status == "passed", replay.model_dump(mode="json")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "assets,expense",
    [("96765.89", "35421.195"), ("100.0005", "20.0005")],
)
async def test_coverage_formula_survives_report_and_native_evidence(assets, expense):
    from tests.vql.test_native_projection import project_source
    from vestry.agents.quant.reports import build_report
    from vestry.application.services.financial_analysis import (
        _annotate_deep_scan_report_dict,
    )
    from vestry.attribution.validation import validate_attribution
    from vestry.domain.financial_metrics import (
        LiquidityCoverage,
        MonthlyCashFlow,
        RunwayMetric,
    )

    coverage = LiquidityCoverage.calculate(
        liquid_assets=assets, average_monthly_expense=expense
    )
    report = build_report(
        expenses=[],
        incomes=[],
        cash_flow=MonthlyCashFlow.from_rows([]),
        burn_stats={"mean": 0, "median": 0, "std": 0, "mad": 0},
        runway=RunwayMetric.unavailable(),
        tx_count=1,
        reporting_currency="HKD",
        analysis_scope={
            "window": {"start_date": "2026-04-01", "end_date": "2026-09-30"}
        },
        net_worth={
            "total_assets": assets,
            "total_liabilities": 0,
            "net_worth": assets,
            "reporting_currency": "HKD",
            "assets_breakdown": [],
            "financial_structure": {
                "liquid_assets": assets,
                "liquidity_coverage": coverage.to_dict(),
            },
        },
    )
    # JSON transport and currency-display precision must preserve both inputs
    # and their exact quotient, including amounts below a currency minor unit.
    payload = {
        "reporting_currency": "HKD",
        "report": _annotate_deep_scan_report_dict(
            json.loads(report.model_dump_json()), cash_flow_months=6
        ),
    }
    actual = payload["report"]["metrics"]["net_worth"]["financial_structure"][
        "liquidity_coverage"
    ]
    assert Decimal(actual["months"]) == Decimal(assets) / Decimal(expense)
    assert Decimal(actual["liquid_assets"]) == Decimal(assets)
    assert Decimal(actual["average_monthly_expense"]) == Decimal(expense)
    bundle, snapshot, _ = await project_source(
        "financial", ["health"], payload, {"as_of": "2026-10-17"}
    )
    answer = AnswerAttributor.compile_results(
        references=(scalar_datasets(bundle)["health"]["ref"],), evidence=snapshot
    )
    validation = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert not [
        issue for issue in validation.issues if issue.code.startswith("FORMULA_")
    ]
    assert any(
        formula.expression == "x0 / x1" for formula in answer.attribution.formulas
    )


@pytest.mark.asyncio
async def test_repeated_2000_row_reuse_has_constant_size_and_source_identity(
    monkeypatch,
):
    service, calls = transaction_engine(n=2000)
    original = await service.execute(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    original_json = json.dumps(original, sort_keys=True)
    import vestry.vql.results as results

    def new_identity():
        raise AssertionError("Reused results must retain their owned identity")

    monkeypatch.setattr(results, "uuid4", new_identity)
    previous = validate_bundle(original)
    sizes = []
    for _ in range(10):
        previous = validate_bundle(
            await service.execute_prepared(
                service.prepare(
                    Program.model_validate(
                        {"reuse": [{"name": "records", "result_id": "v1"}]}
                    ),
                    reused={"records": (json.loads(json.dumps(previous)), "records")},
                )
            )
        )
        sizes.append(len(json.dumps(previous)))
        assert len(previous["sources"]) == 1
        assert previous["sources"] == original["sources"]
        assert (
            previous["items"]["records"]["rows"] == original["items"]["records"]["rows"]
        )
        for observation in observation_records(previous):
            resolve_source_locator_context(previous, observation["locator"])
    assert (
        previous["items"]["records"]["result_id"]
        == original["items"]["records"]["result_id"]
    )
    assert len(set(sizes)) == 1
    assert len(calls) == 1
    assert json.dumps(original, sort_keys=True) == original_json


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [0, 2000])
async def test_reuse_imports_only_selected_source_graph_without_mutating_original(size):
    service, calls = transaction_engine(n=size)
    relation = service.catalog.resolve("transaction")
    unrelated = replace(relation, domain="account", producer="unrelated")
    service.catalog = Catalog([relation, unrelated])
    original = await service.execute(
        {
            "queries": [
                {"name": "keep", "domain": "transaction"},
                {"name": "other", "domain": "account"},
            ]
        }
    )
    original_json = json.dumps(original, sort_keys=True)
    result = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {"reuse": [{"name": "selected", "result_id": "v1"}]}
            ),
            reused={"selected": (original, "keep")},
        )
    )
    assert len(calls) == 2
    assert len(result["sources"]) == 1
    assert result["sources"][0]["producer"] == relation.producer
    assert result["items"]["selected"]["source_paths"] == ["sources.0"]
    assert result["items"]["selected"]["rows"] == original["items"]["keep"]["rows"]
    assert json.dumps(original, sort_keys=True) == original_json
    for observation in observation_records(result):
        resolve_source_locator_context(result, observation["locator"])
    if size:
        snapshot, projected = materialize(result)
        answer = AnswerAttributor.compile_results(
            references=(projected["items"]["selected"]["ref"],),
            evidence=snapshot,
        )
        assert (
            len(
                {
                    binding.evidence_id
                    for edge in answer.attribution.edges
                    for binding in edge.bindings
                }
            )
            == size * 2
        )


@pytest.mark.asyncio
async def test_distinct_result_snapshots_share_sources_and_preserve_derivation_proofs():
    calls = []

    async def read(arguments):
        calls.append(arguments)
        return {
            "reporting_currency": "HKD",
            "cash_flow_window": {
                "start_date": "2026-08-01",
                "end_date": "2026-09-30",
            },
            "cash_flow": [
                {"period": "2026-08", "income": "3", "expense": "1", "net": "2"},
                {"period": "2026-09", "income": "7", "expense": "2", "net": "5"},
            ],
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": "L1",
                    "as_of": "2026-10-15",
                    "start_date": "2026-08-01",
                    "end_date": "2026-09-30",
                    "reporting_currency": "HKD",
                }
            ),
        }

    relation = replace(
        build_catalog(None).resolve("financial", "cashflow"), execute=read
    )
    service = DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    original = await service.execute(
        {
            "queries": [
                {
                    "name": "records",
                    "domain": "financial",
                    "view": "cashflow",
                    "parameters": {"as_of": "2026-10-15"},
                }
            ],
            "views": [
                {
                    "name": "total",
                    "source": "records",
                    "aggregates": [{"name": "amount", "op": "sum", "field": "income"}],
                }
            ],
        }
    )
    original = validate_bundle(original)
    assert original["calculation_id"]
    previous = original
    for _ in range(5):
        previous = validate_bundle(
            await service.execute_prepared(
                service.prepare(
                    Program.model_validate(
                        {"reuse": [{"name": "total", "result_id": "v1"}]}
                    ),
                    reused={"total": (previous, "total")},
                )
            )
        )
    result = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [
                        {"name": "a", "result_id": "v1"},
                        {"name": "b", "result_id": "v2"},
                    ]
                }
            ),
            reused={
                "a": (json.loads(json.dumps(original)), "total"),
                "b": (json.loads(json.dumps(previous)), "total"),
            },
        )
    )
    assert len(calls) == 1
    assert len(result["sources"]) == 2  # Domain data and one calculation node.
    assert result["items"]["a"]["rows"] == result["items"]["b"]["rows"]
    assert Decimal(scalar_datasets(result)["a"]["rows"][0]["amount"]) == Decimal("10")
    snapshot, model = materialize(result)
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["a"]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=materialize_tool_evidence(
            "vql", result, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verification.status == "passed", verification.model_dump(mode="json")


@pytest.mark.asyncio
async def test_multi_period_aggregate_scope_and_recomputable_count_after_reuse():
    source = {
        "reporting_currency": "HKD",
        "cash_flow_window": {
            "start_date": "2026-08-01",
            "end_date": "2026-09-30",
        },
        "cash_flow": [
            {
                "period": "2026-09",
                "income": "30.12",
                "expense": "20.05",
                "net": "10.07",
            },
            {
                "period": "2026-08",
                "income": "40.21",
                "expense": "15.03",
                "net": "25.18",
            },
        ],
        "query_scope": scope_payload_with_fingerprint(
            {
                "ledger_id": "L1",
                "as_of": "2026-10-15",
                "start_date": "2026-08-01",
                "end_date": "2026-09-30",
                "reporting_currency": "HKD",
            }
        ),
    }

    async def read(_):
        return source

    relation = replace(
        build_catalog(None).resolve("financial", "cashflow"), execute=read
    )
    engine = DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    bundle = await engine.execute(
        {
            "queries": [
                {
                    "name": "months",
                    "domain": "financial",
                    "view": "cashflow",
                    "parameters": {"as_of": "2026-10-15"},
                }
            ],
            "views": [
                {
                    "name": "totals",
                    "source": "months",
                    "aggregates": [
                        {"name": "income", "op": "sum", "field": "income"},
                        {"name": "expense", "op": "sum", "field": "expense"},
                        {"name": "net", "op": "sum", "field": "net"},
                        {"name": "months", "op": "count"},
                    ],
                }
            ],
        }
    )
    result = await engine.execute_prepared(
        engine.prepare(
            Program.model_validate(
                {"reuse": [{"name": "previous", "result_id": "v1"}]}
            ),
            reused={"previous": (bundle, "totals")},
        )
    )
    snapshot, model = materialize(result)
    for field in ("income", "expense", "net", "months"):
        item = next(
            e
            for e in snapshot.evidence
            if e.locator == result["items"]["previous"]["rows"][0]["cells"][field]
        )
        assert item.quantity.temporal_scope == (
            "2026-08-01/2026-09-30" if field == "months" else None
        )
        scope = item.metadata["scope_payload"]
        assert scope["start_date"] == "2026-08-01"
        assert len(scope["selection"]["member_keys"]) == 2
        from vestry.attribution.source_locator import resolve_source_locator_context

        assert (
            resolve_source_locator_context(
                result, item.metadata["source_scope_locator"]
            ).value["scope_payload"]
            == scope
        )
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["previous"]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=materialize_tool_evidence(
            "vql", result, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verification.status == "passed", verification.model_dump(mode="json")
    count = next(
        e
        for e in verification.evidence
        if any(c.code == "COUNT_SOURCE_RECOMPUTED" for c in e.checks)
    )
    assert count.status == "passed"


@pytest.mark.asyncio
@pytest.mark.parametrize("query_type", ["health", "income_breakdown", "balance"])
async def test_metric_proof_matches_query_scope_after_reuse(query_type):
    income, net = Decimal("10.1234"), Decimal("7.7779")
    source = {
        "reporting_currency": "HKD",
        "report": {
            "meta": {
                "cash_flow_months": 6,
                "query_type": query_type,
                "analysis_scope": {
                    "window": {
                        "start_date": "2026-04-01",
                        "end_date": "2026-09-30",
                    }
                },
            },
            "metrics": {
                "avg_monthly_income": str(income),
                "avg_monthly_net_flow": str(net),
                "savings_rate_percent": str(net / income * 100),
            },
        },
        "query_scope": scope_payload_with_fingerprint(
            {
                "ledger_id": "L1",
                "reporting_currency": "HKD",
                "start_date": "2026-04-01",
                "end_date": "2026-09-30",
            }
        ),
    }
    # Narrow income queries intentionally exclude deep-scan ratios. Exercise
    # their actual relation and prove that inherited report defaults cannot
    # become financial-health facts through VQL's generic field binder.
    view = "income" if query_type == "income_breakdown" else "health"
    if query_type == "income_breakdown":
        source["income_breakdown"] = {
            "period": "last_month",
            "currency": "HKD",
            "total_income": str(income),
            "source_transaction_count": 1,
        }

    async def read(_args):
        return source

    relation = replace(build_catalog(None).resolve("financial", view), execute=read)
    engine = DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    bundle = await engine.execute(
        {
            "queries": [
                {
                    "name": "health",
                    "domain": "financial",
                    "view": view,
                    "parameters": {"as_of": "2026-10-15"},
                }
            ]
        }
    )
    reused = await engine.execute_prepared(
        engine.prepare(
            Program.model_validate(
                {"reuse": [{"name": "previous", "result_id": "v1"}]}
            ),
            reused={"previous": (bundle, "health")},
        )
    )
    snapshot, _ = materialize(reused)
    if query_type == "income_breakdown":
        assert not any(
            e.locator.endswith(".savings_rate_percent") for e in snapshot.evidence
        )
        value = next(
            e for e in snapshot.evidence if e.locator.endswith(".total_income")
        )
        assert value.quantity.decimal_value == income
    else:
        value = next(
            e for e in snapshot.evidence if e.locator.endswith(".savings_rate_percent")
        )
        formula = next(
            f for f in snapshot.formulas if f.output_evidence_id == value.evidence_id
        )
        assert len(formula.input_evidence_ids) == 2
        assert value.kind == "calculation"
    handle = next(h for h in snapshot.handles if h.evidence_id == value.evidence_id)
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=materialize_tool_evidence(
            "vql", reused, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verification.status == "passed", verification.model_dump(mode="json")


@pytest.mark.asyncio
async def test_budget_definition_only_binds_fields_in_its_source_contract():
    source = {
        "availability": "available",
        "month": "2026-10",
        "period_month_count": 1,
        "currency": "HKD",
        "total_amount": 1000,
        "allocated_amount": 500,
        "tag_allocated_amount": 100,
        "unallocated_amount": 500,
        "categories": [
            {
                "category_id": "dining",
                "category_name": "Dining",
                "allocated_amount": 500,
            }
        ],
        "tags": [{"tag": "Food/餐饮~夜", "allocated_amount": 100}],
        "leaf_allocations": [
            {
                "category_id": "lunch",
                "parent_category_id": "dining",
                "name": "Lunch",
                "amount": 200,
            }
        ],
        "query_scope": {"ledger_id": "L1", "month": "2026-10"},
    }

    async def read(_args):
        return source

    relation = replace(
        build_catalog(None).resolve("budget", "definition"), execute=read
    )
    leaves = replace(
        build_catalog(None).resolve("budget", "definition_leaves"), execute=read
    )
    plan = {
        "queries": [
            {
                "name": "budget",
                "domain": "budget",
                "view": "definition",
                "parameters": {"month": "2026-10", "as_of": "2026-10-15"},
            },
            {
                "name": "leaves",
                "domain": "budget",
                "view": "definition_leaves",
                "parameters": {"month": "2026-10", "as_of": "2026-10-15"},
            },
        ]
    }
    bundle = await DomainQueryEngine(
        Catalog([relation, leaves]), session_scope=relational_session
    ).execute(plan)
    for observation in observation_records(bundle):
        resolve_source_locator_context(bundle, observation["locator"])
        for operand in (observation.get("derivation") or {}).get("inputs", []):
            if operand.get("locator"):
                resolve_source_locator_context(bundle, operand["locator"])
    fields = {
        observation["locator"].rsplit(".", 1)[-1]
        for observation in observation_records(bundle)
    }
    assert {
        "allocated_amount",
        "total_amount",
        "unallocated_amount",
        "amount",
    } <= fields
    assert "allocation_pct" not in fields
    snapshot, _ = materialize(bundle)
    assert snapshot.formulas


@pytest.mark.asyncio
async def test_nested_goal_count_preserves_recomputable_scope_and_frontier():
    source = {
        "availability": "available",
        "goals": [],
        "total": 0,
        "query_scope": scope_payload_with_fingerprint(
            {
                "scope_kind": "goal_portfolio",
                "ledger_id": "ledger-goals",
                "entity_scope": "ledger:ledger-goals",
                "as_of": "2026-10-14",
                "timezone": "Asia/Hong_Kong",
                "reporting_currency": "HKD",
                "arguments": {"lifecycle_states": ["active", "paused"]},
            }
        ),
    }

    async def read(_args):
        return source

    relation = replace(build_catalog(None).resolve("goal"), execute=read)
    plan = {"queries": [{"name": "goals", "domain": "goal"}]}
    bundle = await DomainQueryEngine(
        Catalog([relation]), session_scope=relational_session
    ).execute(plan)
    snapshot, _ = materialize(bundle)
    count = next(e for e in snapshot.evidence if e.locator == "sources.0.data.total")
    assert count.metadata["count_source_locator"] == "sources.0.data.goals"
    handle = next(h for h in snapshot.handles if h.evidence_id == count.evidence_id)
    answer = AnswerAttributor.compile(
        raw_markdown="Goals: " + value_anchor(handle.alias, "0"),
        evidence=snapshot,
    )
    attached = materialize_tool_evidence(
        "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
    ).payload
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=plan,
        payload=attached,
        ledger_id="ledger-goals",
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    checks = {c.code: c.status for c in verification.evidence[0].checks}
    assert checks["COUNT_SOURCE_RECOMPUTED"] == "passed"
    assert "QUERY_SCOPE_RECOMPUTED" in checks, verification.model_dump(mode="json")
    assert checks["QUERY_SCOPE_RECOMPUTED"] == "passed"
    assert verification.status == "passed"


@pytest.mark.asyncio
async def test_budget_derived_identity_preserves_forecast_uncertainty():
    from vestry.application.services.ledger_evidence import extract_budget_plan_evidence
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec

    source = {
        "availability": "available",
        "month": "2026-07",
        "currency": "HKD",
        "total_amount": 20000,
        "forecast": {"projected_month_end_amount": 28000},
        "query_scope": {"ledger_id": "L1", "as_of": "2026-07-22"},
    }

    observations = extract_budget_plan_evidence(source)
    # The source extractor owns a formula, not an extra field in the read model.
    assert "projected_overspend_amount" not in source["forecast"]
    observed = next(o for o in observations if o.label == "Projected budget overspend")
    assert (
        observed.locator == "/budget-plan/2026-07/forecast/projected_overspend_amount"
    )
    assert [i.locator for i in observed.derivation.inputs] == [
        "/budget-plan/2026-07/forecast/projected_month_end_amount",
        "/budget-plan/2026-07/total_amount",
    ]
    # Direct evidence publication exercises the shared formula proof path even
    # when this formula is not one of the budget table's authored columns.
    attached = materialize_tool_evidence(
        "vql",
        source,
        ToolEvidenceSpec(
            extractors=(extract_budget_plan_evidence,),
            requires_evidence=True,
        ),
    ).payload
    run = AttributionRun.open(run_id="vql-test", session_id="vql-session")
    run.ingest_tool_result(
        call_id="query",
        tool_name="vql",
        drafts=tuple(
            EvidenceDraft.model_validate(e, strict=False) for e in attached["evidence"]
        ),
    )
    snapshot = run.freeze()
    derived = next(e for e in snapshot.evidence if e.label == observed.label)
    handle = next(h for h in snapshot.handles if h.evidence_id == derived.evidence_id)
    assert derived.quantity.decimal_value == Decimal("8000")
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=attached,
    )
    audit = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    # A forecast input remains uncertain. Relocating it must neither erase
    # its formula/scope nor promote the projection to a verified actual fact.
    reasons = {code for e in audit.evidence for code in e.reason_codes}
    assert "OPAQUE_DERIVATION" in reasons
    assert "SCOPE_PAYLOAD_MISSING" not in reasons
    assert "SOURCE_LOCATOR_UNRESOLVED" not in reasons
    checks = {c.code: c.status for e in audit.evidence for c in e.checks}
    assert checks["DERIVED_LOCATOR_NOT_MATERIALIZED"] == "not_applicable"
