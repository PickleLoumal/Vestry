"""Goal planning uses native source proofs across distinct financial windows."""

from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.attribution.test_formula_subscription_contract import _runtime_tool_def
from tests.test_goal_assessment_service import (
    AnalyticsRepo,
    GoalRepo,
    _factor,
    _goal,
    _revision,
)
from vestry.application.services import goal_assessment
from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import EvidenceDerivationDraft, EvidenceDraft
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun, DerivationResolutionError
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_payload_with_fingerprint,
)
from vestry.attribution.source_snapshot import (
    ToolResultProofPersistenceResult,
    ToolResultSnapshot,
)
from vestry.orchestrator.tool_outcome import ToolOutcomeKind
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.handlers import goals as goal_handlers
from vestry.orchestrator.tools.handlers.quant import build_quant_handlers


class _HouseAnalytics(AnalyticsRepo):
    """Synthetic ledger records; the production Goal evaluator derives the metrics."""

    monthly_expense = Decimal("79270")

    async def resolved_ledger_id(self) -> str:
        return "ledger-1"

    async def get_net_worth(self, *, as_of: date, exact: bool):
        position = await super().get_net_worth(as_of=as_of, exact=exact)
        position["financial_structure"]["liquid_assets"] = Decimal("107798.80")
        return position

    async def get_cashflow_period(self, *, start_date, end_date, buckets):
        result = await super().get_cashflow_period(
            start_date=start_date, end_date=end_date, buckets=buckets
        )
        for bucket in result["buckets"]:
            bucket.update(income=Decimal("100000"), expense=self.monthly_expense)
        return result

    async def get_monthly_cashflow(self, *, window):
        assert set(window.periods) == {"2026-06", "2026-07", "2026-08"}
        return [
            {
                "period": period,
                "income": 35364.4,
                "expense": 28033.36,
                "net": 7331.04,
                "transaction_count": 2,
            }
            for period in window.periods
        ]


@pytest.fixture
async def house_runtime(monkeypatch):
    as_of = date(2026, 9, 11)
    monkeypatch.setattr(goal_assessment, "ledger_business_date", lambda: as_of)
    monkeypatch.setattr(goal_handlers, "ledger_business_date", lambda: as_of)
    revision = _revision(
        "revision-1",
        date(2026, 6, 1),
        _factor("liquid", metric_key="liquid_assets", healthy="1500000"),
    )
    revision["title"] = "Five-year house deposit"
    revision["factors"].append(
        _factor(
            "savings",
            metric_key="savings_rate_percent",
            healthy="30",
            critical="10",
            window={"kind": "trailing_months", "months": 3},
        )
    )
    repository = _HouseAnalytics()
    goal_record = {
        **_goal("house", revision),
        "allowed_lifecycle_targets": ["paused", "archived"],
    }
    service = GoalAssessmentService(
        goal_repository=GoalRepo([goal_record], {"house": [revision]}),
        analytics_repository=repository,
    )

    async def goal_context():
        return service, "ledger-1", "HKD"

    monkeypatch.setattr(goal_handlers, "_build_goal_read_context", goal_context)
    run = AttributionRun.open(run_id="run-house", session_id="session-house")
    snapshots: list[ToolResultSnapshot] = []

    async def retain(snapshot: ToolResultSnapshot):
        snapshots.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    quant = build_quant_handlers(SimpleNamespace(sql_repo=repository))
    handlers = {
        "goal_portfolio_read": goal_handlers.build_goal_handlers()[
            "goal_portfolio_read"
        ],
        "quant_get_cashflow": quant["quant_get_cashflow"],
        "quant_eval_formula": quant["quant_eval_formula"],
    }
    runtime = build_runtime_tool_handlers(
        custom_tool_handlers=handlers,
        tool_defs=tuple(_runtime_tool_def(name) for name in handlers),
        attribution_run=run,
        source_snapshot_sink=retain,
        snapshot_user_id="user-house",
        snapshot_ledger_id="ledger-1",
    )
    goal = await runtime["goal_portfolio_read"]({}, call_id="goal-source")
    assert goal.kind is ToolOutcomeKind.SUCCEEDED, goal.public_payload()
    income = await runtime["quant_get_cashflow"](
        {"months": 3, "as_of": "2026-08-31"}, call_id="income-source"
    )
    assert income.kind is ToolOutcomeKind.SUCCEEDED, income.public_payload()
    entries = goal.public_payload()["evidence"] + income.public_payload()["evidence"]

    def entry(locator: str):
        return next(item for item in entries if item["item"]["locator"] == locator)

    context = {
        "target": entry("goals.0.definition.factors.0.healthy_boundary"),
        "liquid": entry("goals.0.assessment.factors.0.observation.canonical_value"),
        "rate": entry("goals.0.assessment.factors.1.observation.canonical_value"),
        **{f"income_{i}": entry(f"cash_flow.{i}.income") for i in range(3)},
    }
    return SimpleNamespace(
        runtime=runtime,
        run=run,
        snapshots=snapshots,
        context=context,
        handlers=handlers,
        retain=retain,
        goal=goal_record,
        repository=repository,
    )


def _inputs(context):
    return {
        **{name: {"evidence_ref": item["model_ref"]} for name, item in context.items()},
        "horizon": {
            "value": 60,
            "dimension": "month",
            "provenance": "analysis_horizon",
            "start_date": "2026-09-01",
            "end_date": "2031-08-31",
            "month_count": "complete_calendar_months",
        },
        "months": {
            "value": 3,
            "dimension": "month",
            "provenance": "analysis_horizon",
            "start_date": "2026-06-01",
            "end_date": "2026-08-31",
            "month_count": "complete_calendar_months",
        },
        "percent_scale": {
            "value": 100,
            "provenance": "unit_conversion",
            "conversion": "ratio_to_percentage",
        },
    }


def _currency_row(label, formula, *, per_unit=None):
    return {
        "label": label,
        "formula": formula,
        "unit": "currency",
        "currency": "HKD",
        **({"per_unit": per_unit} if per_unit else {}),
    }


@pytest.mark.asyncio
async def test_house_goal_and_cashflow_compose_and_chain_with_snapshot_proofs(
    house_runtime,
):
    case = house_runtime
    # Goal observations retain the producer's actual contract, including no
    # duplicate ledger entity field and a partial Jul-Sep observation window.
    goal_scope = case.context["rate"]["item"]["metadata"]["scope_payload"]
    assert "entity_scope" not in goal_scope
    assert goal_scope["window_start"] == "2026-07-01"
    assert goal_scope["window_end"] == "2026-09-11"
    assert Decimal(
        case.context["rate"]["item"]["quantity"]["decimal_value"]
    ) == Decimal("20.73000000000000000000000003")
    average = "((income_0 + income_1 + income_2) / months)"
    monthly = "((target - liquid) / horizon)"
    outcome = await case.runtime["quant_eval_formula"](
        {
            "formulas": [
                _currency_row("Deposit gap", "target - liquid"),
                _currency_row("Required monthly savings", monthly, per_unit="month"),
                _currency_row("Average monthly income", average, per_unit="month"),
                {
                    "label": "Required savings rate",
                    "formula": f"{monthly}/{average}*percent_scale",
                    "unit": "percentage",
                },
                _currency_row(
                    "Estimated monthly savings",
                    f"{average}*rate/percent_scale",
                    per_unit="month",
                ),
                {
                    "label": "Months at estimated pace",
                    "formula": f"(target-liquid)/({average}*rate/percent_scale)",
                    "unit": "month",
                },
            ],
            "extra_context": _inputs(case.context),
        },
        call_id="house-formulas",
    )
    output = outcome.public_payload()
    assert outcome.kind is ToolOutcomeKind.SUCCEEDED, output
    assert output["success_count"] == 6
    expected = ["1392201.20", "23203.35", "35364.40", "65.61", "7331.04", "189.91"]
    assert [
        Decimal(row["computed"]).quantize(Decimal(".01")) for row in output["results"]
    ] == [Decimal(value) for value in expected]
    savings = next(
        item
        for item in output["evidence"]
        if item["item"]["label"] == "Estimated monthly savings"
    )
    savings_scope = savings["item"]["metadata"]["scope_payload"]
    assert savings_scope["scope_kind"] == "formula_composition"
    assert goal_scope in savings_scope["input_scopes"]
    income_scope = case.context["income_0"]["item"]["metadata"]["scope_payload"]
    assert income_scope in savings_scope["input_scopes"]
    assert income_scope["arguments"] == {"months": 3, "as_of": "2026-08-31"}

    restored = AttributionRun.from_snapshot(case.run.freeze())
    assert restored.freeze() == case.run.freeze()
    resumed_runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            "quant_eval_formula": case.handlers["quant_eval_formula"]
        },
        tool_defs=(_runtime_tool_def("quant_eval_formula"),),
        attribution_run=restored,
        source_snapshot_sink=case.retain,
        snapshot_user_id="user-house",
        snapshot_ledger_id="ledger-1",
    )
    chained = await resumed_runtime["quant_eval_formula"](
        {
            "formulas": [_currency_row("Projected savings", "savings*horizon")],
            "extra_context": {
                "savings": {"evidence_ref": savings["model_ref"]},
                "horizon": _inputs(case.context)["horizon"],
            },
        },
        call_id="house-chained-formula",
    )
    chained_output = chained.public_payload()
    assert chained.kind is ToolOutcomeKind.SUCCEEDED, chained_output
    assert (
        canonical_scope_payload(chained_output["results"][0]["derived_scope"])
        == savings_scope
    )
    calculation_entries = [
        item
        for item in output["evidence"] + chained_output["evidence"]
        if item["item"]["kind"] == "calculation"
    ]
    assert len(calculation_entries) == 7
    answer = AnswerAttributor.compile(
        raw_markdown="| Result | Value |\n|---|---|\n"
        + "\n".join(
            f"| {item['item']['label']} | "
            f"{value_anchor(item['handle']['alias'], item['item']['display_value'])} |"
            for item in calculation_entries
        ),
        evidence=restored.freeze(),
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="run-house", source_snapshots=tuple(case.snapshots)
    )
    assert verification.status == "passed", verification.model_dump_json(indent=2)
    assert verification.checked_numeric_evidence_count == 7
    verified = {item.evidence_id: item for item in verification.evidence}
    for entry in calculation_entries:
        assert "FORMULA_INPUTS_VERIFIED" in {
            check.code for check in verified[entry["item"]["evidence_id"]].checks
        }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "metric",
    [
        "monthly_income",
        "monthly_expense",
        "monthly_net_cash_flow",
        "savings_rate_percent",
        "liquidity_coverage_months",
        "survival_runway_months",
    ],
)
async def test_goal_flow_metrics_replay_exact_producer_proofs(house_runtime, metric):
    case = house_runtime
    if metric == "survival_runway_months":
        case.repository.monthly_expense = Decimal("120000")
    case.goal["definition"]["factors"] = [
        _factor(
            "flow-metric",
            metric_key=metric,
            window={"kind": "trailing_months", "months": 3},
            healthy="30",
            critical="10",
        )
    ]
    outcome = await case.runtime["goal_portfolio_read"]({}, call_id="goal-flow-source")
    assert outcome.kind is ToolOutcomeKind.SUCCEEDED, outcome.public_payload()
    entries = [
        entry
        for entry in outcome.public_payload()["evidence"]
        if entry["item"]["locator"]
        in {
            "goals.0.assessment.factors.0.observation.canonical_value",
            "goals.0.assessment.factors.0.signed_gap",
            "goals.0.assessment.factors.0.normalized_margin",
        }
    ]
    assert len(entries) == 3
    answer = AnswerAttributor.compile(
        raw_markdown="| Metric | Value |\n|---|---|\n"
        + "\n".join(
            f"| {entry['item']['label']} | "
            f"{value_anchor(entry['handle']['alias'], entry['item']['display_value'])}"
            " |"
            for entry in entries
        ),
        evidence=case.run.freeze(),
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="run-house", source_snapshots=tuple(case.snapshots)
    )
    assert verification.status == "passed", verification.model_dump_json(indent=2)


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["cross_ledger", "tampered_fingerprint"])
async def test_house_formula_rejects_invalid_source_scope(house_runtime, mutation):
    case = house_runtime
    source = case.context["income_0"]["item"]
    metadata = deepcopy(source["metadata"])
    if mutation == "cross_ledger":
        scope = scope_payload_with_fingerprint(
            {
                **metadata["scope_payload"],
                "ledger_id": "another-ledger",
                "entity_scope": "ledger:another-ledger",
            }
        )
        metadata.update(
            scope_payload=canonical_scope_payload(scope),
            scope_fingerprint=scope["scope_fingerprint"],
        )
    else:
        metadata["scope_fingerprint"] = "0" * 64
    draft = EvidenceDraft.model_validate(
        {
            key: source[key]
            for key in (
                "source",
                "kind",
                "label",
                "display_value",
                "quantity",
                "source_revision",
                "locator",
            )
        }
        | {
            "metadata": metadata,
            "quantity": {
                **source["quantity"],
                "decimal_value": Decimal(source["quantity"]["decimal_value"]),
            },
        }
    )
    (handle,) = case.run.ingest_tool_result(
        call_id="mutated-income", tool_name="quant_get_cashflow", drafts=[draft]
    )
    references = ModelEvidenceReferenceIndex.from_snapshot(case.run.freeze())
    inputs = _inputs(case.context)
    inputs["income_0"] = {
        "evidence_ref": references.reference_for_evidence_id(handle.evidence_id)
    }
    outcome = await case.runtime["quant_eval_formula"](
        {
            "formulas": [
                _currency_row(
                    "Estimated monthly savings",
                    "income_0/months*rate/percent_scale",
                    per_unit="month",
                )
            ],
            "extra_context": inputs,
        },
        call_id="invalid-house-formula",
    )
    output = outcome.public_payload()
    assert outcome.kind is ToolOutcomeKind.HANDLER_FAILED, output
    assert output["results"][0]["error_code"] == "formula_scope_mismatch"
    assert output.get("evidence") in (None, [])


@pytest.mark.asyncio
async def test_house_formula_rejects_output_scope_restamping(house_runtime):
    case = house_runtime
    outcome = await case.runtime["quant_eval_formula"](
        {
            "formulas": [
                _currency_row(
                    "Estimated monthly savings",
                    "income_0/months*rate/percent_scale",
                    per_unit="month",
                )
            ],
            "extra_context": _inputs(case.context),
        },
        call_id="valid-house-formula",
    )
    assert outcome.kind is ToolOutcomeKind.SUCCEEDED, outcome.public_payload()
    snapshot = case.run.freeze()
    result = next(
        item for item in snapshot.evidence if item.label == "Estimated monthly savings"
    )
    formula = next(
        item
        for item in snapshot.formulas
        if item.output_evidence_id == result.evidence_id
    )
    aliases = {handle.evidence_id: handle.alias for handle in snapshot.handles}
    # Replacing inherited inputs with the current tool's own query scope must
    # remain invalid even when the replacement fingerprint is internally valid.
    restamped = outcome.public_payload()["query_scope"]
    draft = EvidenceDraft(
        source=result.source,
        kind=result.kind,
        label=result.label,
        display_value=result.display_value,
        quantity=result.quantity,
        source_revision=result.source_revision,
        locator=result.locator,
        metadata={
            **result.metadata,
            "scope_payload": canonical_scope_payload(restamped),
            "scope_fingerprint": restamped["scope_fingerprint"],
        },
        derivation=EvidenceDerivationDraft(
            expression=formula.expression,
            inputs=tuple(
                {"alias": aliases[item]} for item in formula.input_evidence_ids
            ),
        ),
    )
    with pytest.raises(DerivationResolutionError, match="does not inherit"):
        case.run.ingest_tool_result(
            call_id="restamped-house-formula",
            tool_name="quant_eval_formula",
            drafts=[draft],
        )
    assert case.run.freeze() == snapshot
