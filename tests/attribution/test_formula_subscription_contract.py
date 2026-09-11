from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_payload_with_fingerprint,
)
from vestry.attribution.source_snapshot import (
    ToolResultProofPersistenceResult,
    ToolResultSnapshot,
)
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.attribution.user_evidence import user_quantity_evidence
from vestry.orchestrator import tools as orchestrator_tools
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_outcome import ToolOutcomeKind
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.orchestrator.tools.handlers.quant import build_quant_handlers
from vestry.orchestrator.tools.model_projection import (
    project_subscriptions_for_model,
)


def _runtime_tool_def(name: str) -> ToolDef:
    registry = orchestrator_tools.create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=None,
    )
    return next(tool for tool in registry.tool_defs if tool.name == name)


@pytest.mark.asyncio
async def test_formula_compares_user_budget_with_same_ledger_spending_scope() -> None:
    class Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-1"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    run = AttributionRun.open(
        run_id="run-user-budget-comparison",
        session_id="session-user-budget-comparison",
    )
    budget = run.ingest_tool_result(
        call_id="user-query",
        tool_name="user_input",
        drafts=user_quantity_evidence(
            "本月预算16000",
            reporting_currency="HKD",
            reporting_ledger_id="ledger-1",
        ),
    )[0]
    spending_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "reporting_currency": "HKD",
            "window": {"start_date": "2026-07-01", "end_date": "2026-07-27"},
        }
    )
    spending = run.ingest_tool_result(
        call_id="call-expenses",
        tool_name="quant_get_expenses",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Total Expense",
                display_value="HKD 23,282.12",
                quantity={
                    "decimal_value": Decimal("23282.12"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="expenses-v1",
                locator="expense_breakdown.total_expense",
                metadata={
                    "scope_kind": "financial_query",
                    "scope_payload": canonical_scope_payload(spending_scope),
                    "scope_fingerprint": spending_scope["scope_fingerprint"],
                    "ledger_id": "ledger-1",
                },
            )
        ],
    )[0]
    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            "quant_eval_formula": build_quant_handlers(
                SimpleNamespace(sql_repo=Repo())
            )["quant_eval_formula"],
        },
        tool_defs=(_runtime_tool_def("quant_eval_formula"),),
        attribution_run=run,
    )
    references = ModelEvidenceReferenceIndex.from_snapshot(run.freeze())

    output = (
        await runtime["quant_eval_formula"](
            {
                "formulas": [
                    {
                        "label": "Amount over user budget",
                        "formula": "actual_spending - user_budget",
                        "unit": "currency",
                        "currency": "HKD",
                        "scope_relation": "comparison",
                    }
                ],
                "extra_context": {
                    "actual_spending": {
                        "evidence_ref": references.reference_for_evidence_id(
                            spending.evidence_id
                        ),
                    },
                    "user_budget": {
                        "evidence_ref": references.reference_for_evidence_id(
                            budget.evidence_id
                        ),
                    },
                },
            },
            call_id="call-budget-comparison",
        )
    ).public_payload()

    assert "results" in output, output
    assert output["results"][0]["ok"] is True
    assert output["results"][0]["computed"] == "7282.12"
    assert any(entry["item"]["kind"] == "calculation" for entry in output["evidence"])


@pytest.mark.asyncio
async def test_formula_reconciles_live_ledger_user_fact_and_historical_profile(
) -> None:
    class Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-hotel"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    run = AttributionRun.open(
        run_id="run-hotel-rent-reconciliation",
        session_id="session-hotel-rent-reconciliation",
    )
    query = (
        "我这个月住酒店花了多少钱？其实房东说体谅我，"  # noqa: RUF001
        "所以下个月房租只需要付1500块。于是，如果我的房租是按照账面计算的话，"  # noqa: RUF001
        "这个酒店实际上花了多少？"  # noqa: RUF001
    )
    (rent_paid,) = run.ingest_tool_result(
        call_id="user-query",
        tool_name="user_input",
        drafts=user_quantity_evidence(
            query,
            reporting_currency="HKD",
            reporting_ledger_id="ledger-hotel",
        ),
    )
    (rent_book,) = run.ingest_tool_result(
        call_id="profile",
        tool_name="dream_profile_context",
        drafts=[
            EvidenceDraft(
                source="user",
                source_authority="historical_profile",
                kind="fact",
                label="Book rent",
                display_value="HKD 5,200.00",
                quantity={
                    "decimal_value": Decimal("5200"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                    "measure": "cash_flow_amount",
                },
                source_revision="profile-v1",
                locator="profile.book_rent",
            )
        ],
    )
    housing_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-hotel",
            "entity_scope": "ledger:ledger-hotel",
            "reporting_currency": "HKD",
            "window": {"start_date": "2026-08-01", "end_date": "2026-08-21"},
        }
    )
    (housing,) = run.ingest_tool_result(
        call_id="expenses",
        tool_name="quant_get_expenses",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Housing total",
                display_value="HKD 9,207.15",
                quantity={
                    "decimal_value": Decimal("9207.15"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                    "measure": "cash_flow_amount",
                },
                source_revision="expenses-v1",
                locator="expense_breakdown.housing",
                metadata={
                    "scope_payload": canonical_scope_payload(housing_scope),
                    "scope_fingerprint": housing_scope["scope_fingerprint"],
                },
            )
        ],
    )
    references = ModelEvidenceReferenceIndex.from_snapshot(run.freeze())
    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            "quant_eval_formula": build_quant_handlers(
                SimpleNamespace(sql_repo=Repo())
            )["quant_eval_formula"],
        },
        tool_defs=(_runtime_tool_def("quant_eval_formula"),),
        attribution_run=run,
    )

    outcome = await runtime["quant_eval_formula"](
        {
            "formulas": [
                {
                    "label": "Hotel total",
                    "formula": "housing - rent_book",
                    "unit": "currency",
                    "currency": "HKD",
                    "scope_relation": "comparison",
                },
                {
                    "label": "Rent discount",
                    "formula": "rent_book - rent_paid",
                    "unit": "currency",
                    "currency": "HKD",
                    "scope_relation": "comparison",
                },
                {
                    "label": "Effective hotel cost",
                    "formula": "housing - rent_book - (rent_book - rent_paid)",
                    "unit": "currency",
                    "currency": "HKD",
                    "scope_relation": "comparison",
                },
            ],
            "extra_context": {
                "housing": {
                    "evidence_ref": references.reference_for_evidence_id(
                        housing.evidence_id
                    )
                },
                "rent_book": {
                    "evidence_ref": references.reference_for_evidence_id(
                        rent_book.evidence_id
                    )
                },
                "rent_paid": {
                    "evidence_ref": references.reference_for_evidence_id(
                        rent_paid.evidence_id
                    )
                },
            },
        },
        call_id="formula",
    )
    output = outcome.public_payload()

    assert outcome.kind is ToolOutcomeKind.SUCCEEDED
    assert [row["computed"] for row in output["results"]] == [
        "4007.15",
        "3700",
        "307.15",
    ]
    assert output["results"][0]["derived_scope"]["scope_kind"] == (
        "formula_comparison"
    )
    assert output["results"][0]["derived_scope"]["unscoped_authorities"] == [
        "historical_profile"
    ]
    assert len(output["evidence"]) == 3


@pytest.mark.asyncio
async def test_formula_applies_retrieved_policy_threshold_to_live_scope() -> None:
    class Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-policy"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    run = AttributionRun.open(
        run_id="run-policy-threshold",
        session_id="session-policy-threshold",
    )
    (target,) = run.ingest_tool_result(
        call_id="retrieved-profile",
        tool_name="dream_profile_context",
        drafts=user_quantity_evidence("目标储蓄率为 15%。"),
    )
    income_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-policy",
            "entity_scope": "ledger:ledger-policy",
            "reporting_currency": "HKD",
            "window": {"start_date": "2026-07-01", "end_date": "2026-07-31"},
        }
    )
    income = run.ingest_tool_result(
        call_id="call-income",
        tool_name="quant_get_income",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Monthly income",
                display_value="HKD 40,000.00",
                quantity={
                    "decimal_value": Decimal("40000"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                },
                source_revision="income-v1",
                locator="income.total",
                metadata={
                    "scope_payload": canonical_scope_payload(income_scope),
                    "scope_fingerprint": income_scope["scope_fingerprint"],
                },
            )
        ],
    )[0]
    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            "quant_eval_formula": build_quant_handlers(
                SimpleNamespace(sql_repo=Repo())
            )["quant_eval_formula"],
        },
        tool_defs=(_runtime_tool_def("quant_eval_formula"),),
        attribution_run=run,
    )
    references = ModelEvidenceReferenceIndex.from_snapshot(run.freeze())

    outcome = await runtime["quant_eval_formula"](
        {
            "formulas": [
                {
                    "label": "Monthly savings target",
                    "formula": "income * target_rate / percent_scale",
                    "unit": "currency",
                    "currency": "HKD",
                }
            ],
            "extra_context": {
                "income": {
                    "evidence_ref": references.reference_for_evidence_id(
                        income.evidence_id
                    ),
                },
                "target_rate": {
                    "evidence_ref": references.reference_for_evidence_id(
                        target.evidence_id
                    ),
                },
                "percent_scale": {
                    "value": 100,
                    "dimension": "scalar",
                    "provenance": "unit_conversion",
                    "conversion": "ratio_to_percentage",
                },
            },
        },
        call_id="call-policy-formula",
    )
    output = outcome.public_payload()

    assert outcome.kind is ToolOutcomeKind.SUCCEEDED
    assert output["batch_status"] == "success"
    assert output["results"][0]["computed"] == "6000"
    assert output["results"][0]["derived_scope"]["ledger_id"] == "ledger-policy"
    assert any(entry["item"]["kind"] == "calculation" for entry in output["evidence"])


@pytest.mark.asyncio
async def test_failed_formula_batch_crosses_normalized_handler_as_error() -> None:
    class Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-failed-formula"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            "quant_eval_formula": build_quant_handlers(
                SimpleNamespace(sql_repo=Repo())
            )["quant_eval_formula"],
        },
        tool_defs=(_runtime_tool_def("quant_eval_formula"),),
        attribution_run=AttributionRun.open(
            run_id="run-failed-formula",
            session_id="session-failed-formula",
        ),
    )

    outcome = await runtime["quant_eval_formula"](
        {
            "formulas": [
                {
                    "label": "Unbound formula",
                    "formula": "missing_input",
                    "unit": "scalar",
                }
            ]
        },
        call_id="call-failed-formula",
    )
    output = outcome.public_payload()

    assert outcome.kind is ToolOutcomeKind.HANDLER_FAILED
    assert outcome.event_status == "error"
    assert outcome.error_code == "formula_batch_failed"
    assert output["batch_status"] == "failed"
    assert output["results"][0]["error_code"] == "formula_input_missing"
    assert output.get("evidence") in (None, [])


@pytest.mark.asyncio
async def test_formula_calendar_conversion_supports_subscription_payback() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "label": "Current annual cost",
                "formula": "monthly_charge * months_per_year",
                "unit": "currency",
                "currency": "HKD",
            },
            {
                "label": "Annual plan monthly equivalent",
                "formula": "annual_offer / months_per_year",
                "unit": "currency",
                "currency": "HKD",
                "per_unit": "month",
            },
            {
                "label": "Payback period",
                "formula": (
                    "annual_offer / (monthly_charge - annual_offer / months_per_year)"
                ),
                "unit": "month",
            },
        ],
        extra_context={
            "monthly_charge": {
                "value": "148.00",
                "evidence_alias": "e_11111111111111111111",
            },
            "annual_offer": {
                "value": "1188.00",
                "evidence_alias": "e_22222222222222222222",
            },
            "months_per_year": {
                "value": 12,
                "dimension": "month",
                "provenance": "unit_conversion",
                "conversion": "months_per_year",
            },
        },
        _quantity_context={
            "monthly_charge": {
                "decimal_value": Decimal("148.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "per_unit": "month",
                "measure": "subscription_recurring_charge",
            },
            "annual_offer": {
                "decimal_value": Decimal("1188.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "measure": "subscription_recurring_charge",
            },
        },
    )

    assert [result["ok"] for result in payload["results"]] == [True, True, True]
    assert payload["results"][0]["computed"] == "1776.00"
    assert payload["results"][1]["computed"] == "99.00"
    assert Decimal(payload["results"][2]["computed"]).quantize(
        Decimal("0.01")
    ) == Decimal("24.24")


@pytest.mark.asyncio
async def test_formula_daily_rate_times_duration_uses_published_per_unit() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "label": "Stay budget",
                "formula": "remaining_daily_budget * stay_days",
                "unit": "currency",
                "currency": "HKD",
            }
        ],
        extra_context={
            "remaining_daily_budget": {
                "value": "1181.82",
                "evidence_alias": "e_11111111111111111111",
            },
            "stay_days": {
                "value": 4,
                "evidence_alias": "e_22222222222222222222",
            },
        },
        _quantity_context={
            "remaining_daily_budget": {
                "decimal_value": Decimal("1181.82"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "per_unit": "day",
                "measure": "budget_amount",
            },
            "stay_days": {
                "decimal_value": Decimal("4"),
                "dimension": "duration",
                "canonical_unit": "day",
            },
        },
    )

    assert payload["results"][0]["ok"] is True
    assert payload["results"][0]["computed"] == "4727.28"


@pytest.mark.asyncio
async def test_bad_price_proof_only_fails_dependent_formula() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl

    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "label": "Unverified annual offer",
                "formula": "annual_offer / months_per_year",
                "unit": "currency",
                "currency": "HKD",
                "per_unit": "month",
            },
            {
                "label": "Current annual cost",
                "formula": "monthly_charge * months_per_year",
                "unit": "currency",
                "currency": "HKD",
            },
        ],
        extra_context={
            "monthly_charge": {
                "value": "148.00",
                "evidence_alias": "e_11111111111111111111",
            },
            "annual_offer": {"value": "1188.00"},
            "months_per_year": {
                "value": 12,
                "dimension": "month",
                "provenance": "unit_conversion",
                "conversion": "months_per_year",
            },
        },
        _quantity_context={
            "monthly_charge": {
                "decimal_value": Decimal("148.00"),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "per_unit": "month",
                "measure": "subscription_recurring_charge",
            }
        },
    )

    assert payload["results"][0]["ok"] is False
    assert payload["results"][0]["error_code"] == "formula_input_proof_failed"
    assert payload["results"][0]["invalid_inputs"] == ["annual_offer"]
    assert payload["results"][1]["ok"] is True
    assert payload["results"][1]["computed"] == "1776.00"


def test_subscription_projection_groups_alias_with_cadence() -> None:
    source = {
        "subscriptions": [
            {
                "id": "sub-adobe",
                "name": "Adobe Photography Plan",
                "amount": 148.0,
                "currency": "HKD",
                "frequency": "monthly",
                "source_url": "https://www.adobe.com/pricing",
                "account_id": "account-card",
                "account_name": "Card",
                "card_network": "visa",
                "card_last4": "1234",
                "tags": [],
                "auto_post": False,
                "active": True,
            }
        ],
        "count": 1,
        "active_only": True,
        "frequency_currency_totals": [
            {
                "frequency": "monthly",
                "currency": "HKD",
                "amount": 148.0,
                "count": 1,
            }
        ],
        "duplicate_groups": [],
    }
    attached = _attach_evidence("ledger_subscriptions_read", source)
    run = AttributionRun.open(run_id="run-subscription", session_id="session-sub")
    drafts = [
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    ]
    handles = run.ingest_tool_result(
        call_id="call-subscriptions",
        tool_name="ledger_subscriptions_read",
        drafts=drafts,
    )
    snapshot = run.freeze()
    items = {item.evidence_id: item for item in snapshot.evidence}
    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    materialized = {
        **attached,
        "evidence": [
            {
                **MaterializedToolEvidence(
                    model_ref=references.reference_for_evidence_id(handle.evidence_id),
                    handle=handle,
                    item=items[handle.evidence_id],
                ).model_dump(mode="json"),
            }
            for handle in handles
        ],
    }

    projected = project_subscriptions_for_model(materialized)
    charge = projected["subscriptions"][0]["current_charge"]
    charge_handle = next(
        handle
        for handle in handles
        if references.reference_for_evidence_id(handle.evidence_id) == charge["ref"]
    )
    evidence_item = items[charge_handle.evidence_id]

    assert projected["subscriptions"][0]["frequency"] == "monthly"
    assert charge["value"] == "HKD 148.00"
    assert projected["count"]["value"] == "1"
    projected_total = projected["frequency_currency_totals"][0]
    assert projected_total["frequency"] == "monthly"
    assert projected_total["currency"] == "HKD"
    assert projected_total["count"]["value"] == "1"
    assert projected_total["amount"]["ref"].startswith("v")
    assert projected_total["amount"]["value"] == "HKD 148.00"
    assert evidence_item.quantity is not None
    assert evidence_item.quantity.per_unit == "month"
    assert evidence_item.quantity.entity_scope == "subscription:sub-adobe"


@pytest.mark.asyncio
@pytest.mark.parametrize("calendar_horizon", [False, True])
async def test_subscription_annualization_passes_snapshot_verification(
    calendar_horizon: bool,
) -> None:
    class Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-subscription"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    source = {
        "subscriptions": [
            {
                "id": "sub-adobe",
                "name": "Adobe Photography Plan",
                "amount": 148.0,
                "currency": "HKD",
                "frequency": "monthly",
                "source_url": "https://www.adobe.com/pricing",
                "account_id": "account-card",
                "account_name": "Card",
                "card_network": "visa",
                "card_last4": "1234",
                "tags": [],
                "auto_post": False,
                "active": True,
            }
        ],
        "count": 1,
        "active_only": True,
        "as_of": "2026-08-21",
        "duplicate_groups": [],
        "frequency_currency_totals": [
            {
                "frequency": "monthly",
                "currency": "HKD",
                "amount": 148.0,
                "count": 1,
            }
        ],
    }

    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-subscription",
            "entity_scope": "ledger:ledger-subscription",
            "as_of": source["as_of"],
            "timezone": "Asia/Hong_Kong",
            "active_only": True,
        }
    )
    source.update(query_scope=scope, scope_fingerprint=scope["scope_fingerprint"])

    async def subscriptions_handler(_arguments: dict[str, object]) -> dict:
        return source

    run = AttributionRun.open(
        run_id="run-subscription-posthoc",
        session_id="session-subscription-posthoc",
    )
    snapshots: list[ToolResultSnapshot] = []

    async def retain(
        snapshot: ToolResultSnapshot,
    ) -> ToolResultProofPersistenceResult:
        snapshots.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            "ledger_subscriptions_read": subscriptions_handler,
            "quant_eval_formula": build_quant_handlers(
                SimpleNamespace(sql_repo=Repo())
            )["quant_eval_formula"],
        },
        tool_defs=(
            _runtime_tool_def("ledger_subscriptions_read"),
            _runtime_tool_def("quant_eval_formula"),
        ),
        attribution_run=run,
        source_snapshot_sink=retain,
        snapshot_user_id="user-subscription",
        snapshot_ledger_id="ledger-subscription",
    )
    subscription_output = (
        await runtime["ledger_subscriptions_read"](
            {"active_only": True},
            call_id="call-subscription-source",
        )
    ).public_payload()
    charge = next(
        item
        for item in subscription_output["evidence"]
        if item["item"]["label"] == "Adobe Photography Plan subscription amount"
    )
    formula_output = (
        await runtime["quant_eval_formula"](
            {
                "formulas": [
                    {
                        "label": "Adobe current annual cost",
                        "formula": "monthly_charge * months_per_year",
                        "unit": "currency",
                        "currency": "HKD",
                    }
                ],
                "extra_context": {
                    "monthly_charge": {"evidence_ref": charge["model_ref"]},
                    "months_per_year": {
                        "value": 12,
                        "dimension": "month",
                        **(
                            {
                                "provenance": "analysis_horizon",
                                "start_date": "2026-01-01",
                                "end_date": "2026-12-31",
                                "month_count": "complete_calendar_months",
                            }
                            if calendar_horizon
                            else {
                                "provenance": "unit_conversion",
                                "conversion": "months_per_year",
                            }
                        ),
                    },
                },
            },
            call_id="call-subscription-formula",
        )
    ).public_payload()
    formula_alias = next(
        item["handle"]["alias"]
        for item in formula_output["evidence"]
        if item["item"]["kind"] == "calculation"
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Annualized cost [value:{formula_alias}].",
        evidence=run.freeze(),
    )

    verification = verify_answer_snapshot(
        answer,
        interaction_id="run-subscription-posthoc",
        source_snapshots=tuple(snapshots),
    )
    assert verification.status == "passed", verification.model_dump(mode="json")
    formula_result = next(
        item
        for item in verification.evidence
        if item.evidence_id
        == next(
            evidence.evidence_id
            for evidence in run.freeze().evidence
            if evidence.label == "Adobe current annual cost"
        )
    )
    assert "FORMULA_INPUTS_VERIFIED" in {check.code for check in formula_result.checks}
