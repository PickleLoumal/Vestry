from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.onboarding.budgeting import (
    suggested_category_allocations,
    suggested_tag_allocations,
)
from vestry.onboarding.defaults import starter_categories_draft
from vestry.onboarding.health import build_initial_health_snapshot
from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import OnboardingService
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import onboarding

OWNER_ID = UUID("22222222-2222-2222-2222-222222222222")


class _MustNotApply:
    async def apply(self, **_kwargs):
        raise AssertionError("review must not write formal onboarding objects")


def _client(*, completion_applier=None) -> TestClient:
    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        session_id_factory=lambda: "onboarding-v2-session",
        stage_applier=_MustNotApply(),
        completion_applier=completion_applier,
    )
    app = FastAPI()
    app.include_router(onboarding.router, prefix="/onboarding")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=OWNER_ID,
        username="new-v2-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        via="session",
    )
    app.dependency_overrides[onboarding.get_onboarding_service] = lambda: service
    return TestClient(app)


def _save_and_review(
    client: TestClient,
    step: str,
    draft: dict,
    version: int = 0,
) -> dict:
    saved = client.put(
        f"/onboarding/stages/{step}/draft",
        json={"expected_version": version, "draft": draft},
    )
    assert saved.status_code == 200, saved.text
    reviewed = client.post(
        f"/onboarding/stages/{step}/review",
        json={
            "expected_version": saved.json()["steps"][
                [row["step"] for row in saved.json()["steps"]].index(step)
            ]["version"]
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    return reviewed.json()["state"]


def test_new_user_starts_at_baseline_and_review_advances_without_writes() -> None:
    client = _client()

    started = client.post("/onboarding/start")

    assert started.status_code == 200
    assert [stage["step"] for stage in started.json()["steps"]] == [
        "baseline",
        "profile",
        "accounts",
        "categories",
        "budget",
        "review",
    ]
    assert started.json()["current_step"] == "baseline"

    saved = client.put(
        "/onboarding/stages/baseline/draft",
        json={
            "expected_version": 0,
            "draft": {
                "reporting_currency": "HKD",
                "preferred_name": "Jacky",
                "average_monthly_take_home_income": 40000,
                "average_monthly_all_in_expenses": 28000,
                "income_stability": "stable",
                "expense_tag_percentages": {
                    "Fixed Expenses": 50,
                    "Daily Expenses": 40,
                    "Unexpected Expenses": 10,
                },
            },
        },
    )
    assert saved.status_code == 200

    reviewed = client.post(
        "/onboarding/stages/baseline/review",
        json={"expected_version": 1},
    )

    assert reviewed.status_code == 200
    body = reviewed.json()
    assert body["reviewed_step"] == "baseline"
    assert body["idempotent_retry"] is False
    assert body["state"]["current_step"] == "profile"
    assert body["state"]["steps"][0]["status"] == "reviewed"
    assert body["state"]["steps"][1]["status"] == "draft"


def test_health_snapshot_does_not_double_count_card_installments() -> None:
    snapshot = build_initial_health_snapshot(
        baseline={
            "average_monthly_take_home_income": 40000,
            "average_monthly_all_in_expenses": 28000,
            "income_stability": "stable",
            "expense_tag_percentages": {
                "Fixed Expenses": 50,
                "Daily Expenses": 40,
                "Unexpected Expenses": 10,
            },
        },
        accounts={
            "cash_accounts": [{"balance": 70000}],
            "credit_cards": [
                {
                    "bank_total_exposure": 20000,
                    "credit_limit": 50000,
                    "repayment_behavior": "full",
                }
            ],
            "installments": [
                {
                    "original_total_repayment_amount": 1200,
                    "installments_total": 12,
                    "installments_paid": 2,
                }
            ],
        },
        budget={
            "planned_monthly_savings": 10000,
            "ordinary_expense_budget": 25000,
        },
    )

    assert snapshot["metrics"]["current_monthly_surplus"]["value"] == 12000
    assert snapshot["metrics"]["net_cash_position"]["value"] == 50000
    assert snapshot["metrics"]["card_total_exposure"]["value"] == 20000
    assert snapshot["metrics"]["installment_monthly_payment"]["value"] == 100
    assert snapshot["metrics"]["installment_remaining"]["value"] == 1000
    assert snapshot["metrics"]["planned_monthly_balance"]["value"] == 14900
    assert snapshot["metrics"]["planned_savings_gap"]["value"] == 4900
    assert snapshot["metrics"]["normal_expense_coverage_months"]["value"] == 2.78
    assert snapshot["metrics"]["card_utilization_rate"]["status"] == "elevated"
    assert snapshot["first_action"]["risk"] == "cash_coverage"


def test_completion_applies_all_reviewed_drafts_once_and_returns_health() -> None:
    class _CompletionApplier:
        calls = 0

        async def apply_all(self, **kwargs):
            self.calls += 1
            assert kwargs["idempotency_key"].startswith("onboarding-completion:")
            return {
                "financial_profiles": ["profile-1"],
                "financial_baselines": ["baseline-1"],
                "accounts": ["cash-1", "card-1"],
                "installments": ["installment-1"],
                "categories": ["category-1"],
                "budgets": ["budget-1"],
                "memory_outbox": ["memory-1"],
            }

    applier = _CompletionApplier()
    client = _client(completion_applier=applier)
    client.post("/onboarding/start")
    _save_and_review(
        client,
        "baseline",
        {
            "reporting_currency": "HKD",
            "preferred_name": "Jacky",
            "average_monthly_take_home_income": 40000,
            "average_monthly_all_in_expenses": 28000,
            "income_stability": "stable",
            "expense_tag_percentages": {
                "Fixed Expenses": 50,
                "Daily Expenses": 40,
                "Unexpected Expenses": 10,
            },
        },
    )
    _save_and_review(
        client,
        "profile",
        {
            "age_band": "25_34",
            "employment_status": "employed",
            "risk_posture": "balanced",
            "primary_financial_goal": "Build a six-month emergency fund",
            "household_responsibilities": [],
            "housing_status": "rent",
            "off_ledger_assets": [],
        },
    )
    _save_and_review(
        client,
        "accounts",
        {
            "cash_accounts": [
                {
                    "draft_id": "cash-1",
                    "name": "Everyday cash",
                    "subtype": "checking",
                    "currency_code": "HKD",
                    "balance": 70000,
                }
            ],
            "has_credit_cards": False,
            "credit_cards": [],
            "installments": [],
        },
    )
    categories = starter_categories_draft()
    _save_and_review(client, "categories", categories)
    ordinary_budget = 25000
    state = _save_and_review(
        client,
        "budget",
        {
            "month": date.today().strftime("%Y-%m"),
            "currency": "HKD",
            "planned_monthly_savings": 10000,
            "ordinary_expense_budget": ordinary_budget,
            "category_allocations": suggested_category_allocations(
                ordinary_expense_budget=ordinary_budget,
                categories_draft=categories,
            ),
            "tag_allocations": suggested_tag_allocations(
                ordinary_expense_budget=ordinary_budget,
                expense_tag_percentages={
                    "Fixed Expenses": 50,
                    "Daily Expenses": 40,
                    "Unexpected Expenses": 10,
                },
            ),
        },
    )
    versions = {row["step"]: row["version"] for row in state["steps"]}

    first = client.post("/onboarding/complete", json={"stage_versions": versions})
    retry = client.post("/onboarding/complete", json={"stage_versions": versions})

    assert first.status_code == 200, first.text
    assert retry.status_code == 200, retry.text
    assert first.json()["state"]["status"] == "completed"
    assert first.json()["entity_ids_by_type"]["accounts"] == ["cash-1", "card-1"]
    assert (
        first.json()["health_snapshot"]["metrics"]["current_savings_rate"]["value"]
        == 0.3
    )
    assert first.json()["idempotent_retry"] is False
    assert retry.json()["idempotent_retry"] is True
    assert applier.calls == 1
