"""Goal relations retain period, definition and factor identity at every grain."""

from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.vql_database import relational_session
from tests.support.vql_projection import runtime_datasets
from tests.test_goal_assessment_service import (
    AnalyticsRepo,
    GoalRepo,
    _factor,
    _goal,
    _revision,
)
from tests.vql.test_domain_protocol import inspect_cell, materialize, restored_rows
from vestry.application.services import vql
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.observation_storage import observation_records
from vestry.vql.results import result_observations


@pytest.mark.asyncio
@pytest.mark.parametrize("view", ["default", "health"])
async def test_goal_state_retains_threshold_dependencies_through_reuse_and_import(
    goal_catalog, view
):
    from tests.vql.test_evidence_reuse import proof, reuse
    from vestry.attribution.contracts import AttributionRunSnapshot
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_locator import resolve_source_locator_context

    catalog, _, _ = goal_catalog
    service = DomainQueryEngine(catalog, session_scope=relational_session)
    query = {"name": "raw", "domain": "goal", "view": view}
    if view == "health":
        query["parameters"] = {
            "goal_ids": ["goal-1"],
            "start_date": "2026-06-30",
            "end_date": "2026-08-07",
        }
    bundle = await service.execute(
        {
            "queries": [query],
            "views": [
                {
                    "name": "states",
                    "source": "raw",
                    "columns": ["assessment.health" if view == "default" else "health"],
                }
            ],
            "outputs": ["states"],
        }
    )
    snapshot, model = materialize(bundle)
    expected = {"revision-2": {"120", "60"}}
    if view == "health":
        expected["revision-1"] = {"90", "60"}

    def thresholds(evidence):
        found = {}
        for item in evidence:
            if item.quantity and item.quantity.semantic_role == "goal_threshold":
                found.setdefault(item.source_revision, set()).add(
                    str(item.quantity.decimal_value.normalize())
                )
        return found

    expected = {
        revision: {str(Decimal(value).normalize()) for value in values}
        for revision, values in expected.items()
    }
    assert thresholds(snapshot.evidence) == expected
    for item in observation_records(bundle):
        for path in item.get("metadata", {}).get("state_input_locators", ()):
            resolve_source_locator_context(bundle, path)

    proofs = {"query": proof(bundle, "query")}
    original_ids = {item.evidence_id for item in snapshot.evidence}
    for index in range(3):
        bundle = await reuse(
            service,
            snapshot,
            proofs,
            {
                "reuse": [
                    {
                        "name": "states",
                        "result_id": model["items"]["states"]["result_id"],
                    }
                ]
            },
        )
        call_id = f"reuse-{index}"
        proofs[call_id] = proof(bundle, call_id)
        snapshot, model = materialize(
            bundle, call_id=call_id, run=AttributionRun.from_snapshot(snapshot)
        )
        snapshot = AttributionRunSnapshot.model_validate_json(
            snapshot.model_dump_json()
        )
        assert thresholds(snapshot.evidence) == expected
        assert {item.evidence_id for item in snapshot.evidence} == original_ids
        for item in observation_records(bundle):
            for path in item.get("metadata", {}).get("state_input_locators", ()):
                resolve_source_locator_context(bundle, path)

    table = next(item for item in snapshot.evidence if item.metadata.get("vql_result"))
    imported = AttributionRun.open(run_id="next", session_id=snapshot.session_id)
    imported.import_snapshot(snapshot, evidence_ids=(table.evidence_id,))
    restored = AttributionRunSnapshot.model_validate_json(
        imported.freeze().model_dump_json()
    )
    assert thresholds(restored.evidence) == expected
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["states"]["ref"],), evidence=restored
    )
    assert thresholds(answer.attribution.evidence) == expected
    checked = verify_answer_snapshot(
        answer, interaction_id="next", source_snapshots=tuple(proofs.values())
    )
    assert checked.status == "passed", [
        (item.evidence_id, item.reason_codes)
        for item in checked.evidence
        if item.status != "passed"
    ]


@pytest.mark.asyncio
async def test_equal_thresholds_keep_goal_identity_in_projected_state(goal_catalog):
    catalog, repo, _ = goal_catalog
    other = _revision(
        "revision-3", date(2026, 8, 1), _factor("factor-3", healthy="120")
    )
    repo.goals.append(_goal("goal-2", other))
    repo.revisions["goal-2"] = [other]
    bundle = await DomainQueryEngine(catalog, session_scope=relational_session).execute(
        {
            "queries": [
                {"name": name, "domain": "goal", "parameters": {"goal_ids": [goal_id]}}
                for name, goal_id in (("first", "goal-1"), ("second", "goal-2"))
            ],
            "views": [
                {
                    "name": "state_" + name,
                    "source": name,
                    "columns": ["assessment.health"],
                }
                for name in ("first", "second")
            ],
            "outputs": ["state_first", "state_second"],
        }
    )
    snapshot, _ = materialize(bundle)
    thresholds = [
        item
        for item in snapshot.evidence
        if item.quantity and item.quantity.semantic_role == "goal_threshold"
    ]
    assert len(thresholds) == 4
    assert {
        (item.metadata["goal_id"], item.source_revision) for item in thresholds
    } == {("goal-1", "revision-2"), ("goal-2", "revision-3")}
    assert {item.quantity.decimal_value for item in thresholds} == {
        Decimal(120),
        Decimal(60),
    }


@pytest.fixture
def goal_catalog(monkeypatch):
    monkeypatch.setattr(
        "vestry.application.services.goal_assessment.ledger_business_date",
        lambda: date(2026, 8, 7),
    )
    first = _revision("revision-1", date(2026, 6, 1), _factor("factor-1", healthy="90"))
    second = _revision(
        "revision-2", date(2026, 8, 1), _factor("factor-2", healthy="120")
    )
    repo = GoalRepo([_goal("goal-1", second)], {"goal-1": [first, second]})

    class Analytics(AnalyticsRepo):
        async def resolved_ledger_id(self):
            return "ledger-1"

    analytics = Analytics()
    monkeypatch.setattr(vql, "LedgerGoalRepository", lambda **_: repo)
    monkeypatch.setattr(vql, "LedgerAnalyticsRepository", lambda **_: analytics)
    return vql.build_catalog(CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER), repo, analytics


@pytest.mark.asyncio
async def test_history_relations_share_one_producer_and_keep_period_rule_coordinates(
    goal_catalog,
):
    catalog, repo, analytics = goal_catalog
    parameters = {
        "goal_ids": ["goal-1"],
        "start_date": "2026-06-30",
        "end_date": "2026-08-07",
    }
    views = ("health", "health_factors", "health_rules", "health_inputs")
    program = {
        "queries": [
            {
                "name": "raw_" + view,
                "domain": "goal",
                "view": view,
                "parameters": parameters,
            }
            for view in views
        ],
        "views": [
            {
                "name": view,
                "source": "raw_" + view,
                "columns": list(catalog.resolve("goal", view).columns),
            }
            for view in views
        ],
        "outputs": list(views),
    }
    bundle = await DomainQueryEngine(catalog, session_scope=relational_session).execute(
        program
    )
    assert bundle["reads"] == {"executed": 1, "reused": 0}
    assert repo.batch_load_calls == repo.batch_save_calls == analytics.basis_calls == 1
    snapshot, model = materialize(bundle)
    coding = {"items": runtime_datasets(bundle)}
    scoped_fields = 0
    for view in views:
        for code, shown in zip(
            restored_rows(coding, view), restored_rows(model, view), strict=True
        ):
            for field in shown:
                assert code[field].get("scope") == shown[field].get("scope"), (
                    view,
                    field,
                )
                scoped_fields += bool(shown[field].get("scope"))
    assert scoped_fields > 0
    dates = ["2026-06-30", "2026-07-31", "2026-08-07"]
    for view in views:
        rows = restored_rows(model, view)
        assert [inspect_cell(row["period_end"]) for row in rows] == dates
        assert all(inspect_cell(row["goal_id"]) == "goal-1" for row in rows)
        assert all(
            inspect_cell(row["goal_title"]) == repo.goals[0]["definition"]["title"]
            for row in rows
        )
        assert len({row["key"] for row in bundle["items"][view]["rows"]}) == 3
        assert catalog.resolve("goal", view).columns["period_end"]["format"] == "date"
    history_factors = restored_rows(model, "health_factors")
    assert all("observation.period_state" in row for row in history_factors)
    assert all("observation.source_record_key" not in row for row in history_factors)
    history_observation = bundle["sources"][0]["data"]["series"][0]["points"][0][
        "factors"
    ][0]["observation"]
    assert "source_record_key" in history_observation
    assert bundle["items"]["health_factors"]["grain"] == [
        "goal_id",
        "period_end",
        "factor_rule_id",
    ]
    rules = restored_rows(model, "health_rules")
    assert [inspect_cell(row["id"]) for row in rules] == [
        "factor-1",
        "factor-1",
        "factor-2",
    ]
    assert [inspect_cell(row["healthy_boundary"]) for row in rules] == [
        "90.00 HKD",
        "90.00 HKD",
        "120.00 HKD",
    ]
    periods = restored_rows(model, "health")
    assert [inspect_cell(row["definition_effective_from"]) for row in periods] == [
        "2026-06-01",
        "2026-06-01",
        "2026-08-01",
    ]
    answer = AnswerAttributor.compile_results(
        references=tuple(model["items"][view]["ref"] for view in views),
        evidence=snapshot,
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
        ledger_id="ledger-1",
    )
    audit = verify_answer_snapshot(
        answer, interaction_id=snapshot.run_id, source_snapshots=(proof,)
    )
    assert audit.status == "passed", [
        (item.evidence_id, item.reason_codes)
        for item in audit.evidence
        if item.status != "passed"
    ]


@pytest.mark.asyncio
async def test_goal_assessment_and_optional_funding_are_distinct_native_relations(
    goal_catalog,
):
    catalog, _repo, _analytics = goal_catalog
    views = ("default", "factors", "funding")
    bundle = await DomainQueryEngine(catalog, session_scope=relational_session).execute(
        {
            "queries": [
                {"name": view, "domain": "goal", "view": view} for view in views
            ],
            "outputs": list(views),
        }
    )
    assert bundle["reads"] == {"executed": 1, "reused": 0}
    _, model = materialize(bundle)
    assert set(restored_rows(model, "default")[0]) == {"definition.title", "lifecycle_state"}
    assert "assessment.health" in bundle["items"]["default"]["columns"]
    assert (
        inspect_cell(restored_rows(model, "factors")[0]["observation.canonical_value"])
        == "100.00 HKD"
    )
    factor = restored_rows(model, "factors")[0]
    assert inspect_cell(factor["goal_title"]) == _repo.goals[0]["definition"]["title"]
    assert "observation.period_state" in factor
    assert "observation.metric_key" not in factor
    assert "observation.source_record_key" not in factor
    original = bundle["sources"][0]["data"]["goals"][0]["assessment"]["factors"][0]
    assert original["observation"]["metric_key"] == original["metric_key"]
    assert "source_record_key" in original["observation"]
    funding = restored_rows(model, "funding")[0]
    assert inspect_cell(funding["definition.funding_plan.target_amount"]) is None
    assert funding["definition.funding_plan.target_amount"]["datatype"] == "null"
    assert inspect_cell(funding["funding.current_amount"]) is None
    overview = restored_rows(model, "default")[0]
    assert not any(
        field.startswith(("definition.funding_plan.", "funding.")) for field in overview
    )
    assert not any(field.startswith("assessment.") for field in funding)
    # The source snapshot retains all original information; the catalog owns
    # distinct relations rather than returning the same DTO under two names.
    assert "funding" in bundle["sources"][0]["data"]["goals"][0]


@pytest.mark.asyncio
@pytest.mark.parametrize("metric", ["net_worth", "savings_rate_percent"])
async def test_formula_metadata_is_selectable_from_the_declared_catalog(
    goal_catalog, metric
):
    catalog, repo, _analytics = goal_catalog
    repo.goals[0]["definition"]["factors"] = [
        _factor(
            "factor-2",
            metric_key=metric,
            window={"kind": "trailing_months", "months": 3}
            if metric == "savings_rate_percent"
            else None,
        )
    ]
    fields = [
        "observation.derivation.operation",
        "observation.derivation.expression",
        "observation.derivation.evaluator_version",
    ]
    relation = catalog.resolve("goal", "factors")
    assert all(field in relation.describe()["columns"] for field in fields)
    program = {
        "queries": [{"name": "raw", "domain": "goal", "view": "factors"}],
        "views": [{"name": "formula", "source": "raw", "columns": fields}],
        "outputs": ["formula"],
    }
    bundle = await DomainQueryEngine(catalog, session_scope=relational_session).execute(
        program
    )
    snapshot, model = materialize(bundle)
    cells = restored_rows(model, "formula")[0]
    if metric == "net_worth":
        assert all(inspect_cell(cells[field]) is None for field in fields)
    else:
        assert "observed_income_total" in inspect_cell(cells[fields[1]])
        assert all(cells[field]["datatype"] == "string" for field in fields)
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["formula"]["ref"],), evidence=snapshot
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
        ledger_id="ledger-1",
    )
    audit = verify_answer_snapshot(
        answer, interaction_id=snapshot.run_id, source_snapshots=(proof,)
    )
    # Plain source text retains exact targets even without an underline.
    assert audit.status == "passed", audit.model_dump()
    assert audit.checked_numeric_evidence_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "metric,unit", [("net_worth", "HKD"), ("savings_rate_percent", "percentage_point")]
)
async def test_goal_aggregate_metric_keeps_selected_factor_dimension(
    goal_catalog, metric, unit
):
    from tests.support.vql_projection import scalar_datasets
    from tests.vql.test_set_analysis_postgres import assert_proof

    catalog, repo, _ = goal_catalog
    repo.goals[0]["definition"]["factors"] = [
        _factor("worth", metric_key="net_worth", healthy="120"),
        _factor(
            "saving",
            metric_key="savings_rate_percent",
            healthy="60",
            critical="20",
            window={"kind": "trailing_months", "months": 3},
        ),
    ]
    bundle = await DomainQueryEngine(catalog, session_scope=relational_session).execute(
        {
            "queries": [{"name": "raw", "domain": "goal", "view": "factors"}],
            "views": [
                {
                    "name": "selected",
                    "source": "raw",
                    "where": [{"field": "metric_key", "op": "eq", "value": metric}],
                    "aggregates": [{"name": "gap", "op": "min", "field": "signed_gap"}],
                }
            ],
            "metrics": [{"name": "shortfall", "expression": "-selected.gap"}],
            "outputs": ["shortfall"],
        }
    )
    result = scalar_datasets(bundle)["shortfall"]
    assert Decimal(result["rows"][0]["value"]) == Decimal(
        "20" if metric == "net_worth" else "10"
    )
    assert result["columns"]["value"]["unit"] == unit
    assert result["columns"]["value"].get("currency") == (
        "HKD" if metric == "net_worth" else None
    )
    assert_proof(bundle, "shortfall")


@pytest.mark.asyncio
async def test_goal_catalog_resolves_ledger_owner_at_each_read(monkeypatch):
    from vestry.ledger.tenancy import get_ledger_owner_user_id, ledger_owner_scope

    owners = []

    class Analytics:
        def __init__(self, **_):
            self.owner = get_ledger_owner_user_id()

        async def resolved_ledger_id(self):
            return "ledger-" + self.owner

        async def get_reporting_currency(self):
            return "HKD"

    class Assessment:
        def __init__(self, **kwargs):
            owners.append(kwargs["analytics_repository"].owner)

        async def portfolio(self, **kwargs):
            assert kwargs == {
                "goal_ids": None,
                "lifecycle_states": ("active", "paused"),
                "selection": None,
            }
            return {"goals": [], "total": 0, "as_of": date(2026, 8, 7)}

    monkeypatch.setattr(vql, "LedgerAnalyticsRepository", Analytics)
    monkeypatch.setattr(vql, "GoalAssessmentService", Assessment)
    relation = vql.build_catalog(None).resolve("goal")
    for owner in ("first", "second"):
        with ledger_owner_scope(owner):
            result = await relation.execute(relation.parameters(), source_name="goals")
        assert result["query_scope"]["ledger_id"] == "ledger-" + owner
    assert owners == ["first", "second"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "goal_ids,expected_count", [(None, 2), (["goal-1"], 1), ([], 0)]
)
async def test_goal_universe_precedes_assessment_for_all_portfolio_views(
    goal_catalog, goal_ids, expected_count
):
    catalog, repo, analytics = goal_catalog
    # An unrelated invalid definition would fail assessment if filtering ran
    # after projection. The unselected entity must never be assessed.
    second = _goal("goal-2", repo.revisions["goal-1"][-1])
    if goal_ids is not None:
        second["definition"] = None
    repo.goals.append(second)
    bundle = await DomainQueryEngine(catalog, session_scope=relational_session).execute(
        {
            "queries": [
                {
                    "name": view,
                    "domain": "goal",
                    "view": view,
                    "parameters": {"goal_ids": goal_ids},
                }
                for view in ("default", "funding", "factors")
            ]
        }
    )
    assert bundle["reads"] == {"executed": 1, "reused": 0}
    assert all(item["row_count"] == expected_count for item in bundle["items"].values())
    assert bundle["sources"][0]["parameters"]["goal_ids"] == goal_ids
    assert bundle["items"]["default"]["scope"]["goal_ids"] == goal_ids
    if not expected_count:
        assert not analytics.position_calls
