"""Backend-owned field progress for the onboarding profile animation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from vestry.onboarding.models import (
    ONBOARDING_STEP_ORDER,
    OnboardingStageStatus,
    OnboardingState,
    OnboardingStatus,
    OnboardingStep,
)

OnboardingFormFieldStatus = Literal["completed", "current", "pending", "locked"]


@dataclass(frozen=True, slots=True)
class _FieldSnapshot:
    key: str
    step: OnboardingStep
    complete: bool


def _present(mapping: dict[str, Any], key: str) -> bool:
    if key not in mapping:
        return False
    value = mapping[key]
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list | dict):
        return bool(value)
    return True


def _answered(mapping: dict[str, Any], key: str) -> bool:
    return key in mapping and mapping[key] is not None


def _record(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _records(value: Any) -> list[dict[str, Any]]:
    return [_record(row) for row in value] if isinstance(value, list) else []


def _field(key: str, step: OnboardingStep, complete: bool) -> _FieldSnapshot:
    return _FieldSnapshot(key=key, step=step, complete=complete)


def _baseline_fields(draft: dict[str, Any]) -> list[_FieldSnapshot]:
    tags = _record(draft.get("expense_tag_percentages"))
    step = OnboardingStep.BASELINE
    return [
        _field("baseline.preferred_name", step, _present(draft, "preferred_name")),
        _field(
            "baseline.reporting_currency",
            step,
            _present(draft, "reporting_currency"),
        ),
        _field(
            "baseline.average_monthly_take_home_income",
            step,
            _present(draft, "average_monthly_take_home_income"),
        ),
        _field(
            "baseline.average_monthly_all_in_expenses",
            step,
            _present(draft, "average_monthly_all_in_expenses"),
        ),
        _field("baseline.income_stability", step, _present(draft, "income_stability")),
        _field("baseline.fixed_percentage", step, _present(tags, "Fixed Expenses")),
        _field("baseline.daily_percentage", step, _present(tags, "Daily Expenses")),
        _field(
            "baseline.unexpected_percentage",
            step,
            _present(tags, "Unexpected Expenses"),
        ),
    ]


def _profile_fields(draft: dict[str, Any]) -> list[_FieldSnapshot]:
    step = OnboardingStep.PROFILE
    return [
        _field("profile.age_band", step, _present(draft, "age_band")),
        _field("profile.employment_status", step, _present(draft, "employment_status")),
        _field("profile.risk_posture", step, _present(draft, "risk_posture")),
        _field(
            "profile.primary_financial_goal",
            step,
            _present(draft, "primary_financial_goal"),
        ),
        _field(
            "profile.household_responsibilities",
            step,
            _answered(draft, "household_responsibilities"),
        ),
        _field(
            "profile.off_ledger_assets",
            step,
            _answered(draft, "off_ledger_assets"),
        ),
        _field(
            "profile.housing_status",
            step,
            _present(draft, "housing_status"),
        ),
    ]


def _accounts_fields(draft: dict[str, Any]) -> list[_FieldSnapshot]:
    step = OnboardingStep.ACCOUNTS
    fields: list[_FieldSnapshot] = []
    cash_accounts = _records(draft.get("cash_accounts"))
    for index, account in enumerate(cash_accounts or [{}]):
        prefix = f"accounts.cash.{index}"
        fields.extend(
            [
                _field(f"{prefix}.name", step, _present(account, "name")),
                _field(f"{prefix}.balance", step, _present(account, "balance")),
                _field(
                    f"{prefix}.currency_code",
                    step,
                    _present(account, "currency_code"),
                ),
            ]
        )

    has_card_answer = isinstance(draft.get("has_credit_cards"), bool)
    has_cards = draft.get("has_credit_cards") is True
    credit_cards = _records(draft.get("credit_cards"))
    if not has_card_answer or has_cards:
        for index, card in enumerate(credit_cards or [{}]):
            prefix = f"accounts.cards.{index}"
            fields.extend(
                [
                    _field(
                        f"{prefix}.name",
                        step,
                        has_card_answer and _present(card, "name"),
                    ),
                    _field(
                        f"{prefix}.network",
                        step,
                        has_card_answer and _present(card, "card_network"),
                    ),
                    _field(
                        f"{prefix}.last4",
                        step,
                        has_card_answer and _present(card, "card_last4"),
                    ),
                    _field(
                        f"{prefix}.exposure",
                        step,
                        has_card_answer and _present(card, "bank_total_exposure"),
                    ),
                    _field(
                        f"{prefix}.limit",
                        step,
                        has_card_answer and _present(card, "credit_limit"),
                    ),
                ]
            )

    for index, installment in enumerate(_records(draft.get("installments"))):
        prefix = f"accounts.installments.{index}"
        fields.extend(
            [
                _field(f"{prefix}.name", step, _present(installment, "name")),
                _field(
                    f"{prefix}.total",
                    step,
                    _present(installment, "original_total_repayment_amount"),
                ),
                _field(
                    f"{prefix}.progress",
                    step,
                    _present(installment, "installments_paid")
                    and _present(installment, "installments_total"),
                ),
            ]
        )
    has_subscription_answer = isinstance(draft.get("has_subscriptions"), bool)
    has_subscriptions = draft.get("has_subscriptions") is True
    subscriptions = _records(draft.get("subscriptions"))
    if not has_subscription_answer or has_subscriptions:
        for index, subscription in enumerate(subscriptions or [{}]):
            prefix = f"accounts.subscriptions.{index}"
            fields.extend(
                [
                    _field(
                        f"{prefix}.name",
                        step,
                        has_subscription_answer and _present(subscription, "name"),
                    ),
                    _field(
                        f"{prefix}.amount",
                        step,
                        has_subscription_answer and _present(subscription, "amount"),
                    ),
                    _field(
                        f"{prefix}.currency",
                        step,
                        has_subscription_answer
                        and _present(subscription, "currency"),
                    ),
                    _field(
                        f"{prefix}.frequency",
                        step,
                        has_subscription_answer
                        and _present(subscription, "frequency"),
                    ),
                    _field(
                        f"{prefix}.billing_anchor_date",
                        step,
                        has_subscription_answer
                        and _present(subscription, "billing_anchor_date"),
                    ),
                    _field(
                        f"{prefix}.account",
                        step,
                        has_subscription_answer
                        and _present(subscription, "account_draft_id"),
                    ),
                ]
            )
    return fields


def _categories_fields(draft: dict[str, Any]) -> list[_FieldSnapshot]:
    step = OnboardingStep.CATEGORIES
    categories = _records(draft.get("categories"))
    fields = [
        _field("categories.hierarchy_mode", step, _present(draft, "hierarchy_mode")),
        _field("categories.count", step, bool(categories)),
    ]
    fields.extend(
        _field(f"categories.item.{index}", step, _present(category, "name"))
        for index, category in enumerate(categories)
    )
    return fields


def _budget_fields(draft: dict[str, Any]) -> list[_FieldSnapshot]:
    step = OnboardingStep.BUDGET
    return [
        _field("budget.month", step, _present(draft, "month")),
        _field("budget.currency", step, _present(draft, "currency")),
        _field(
            "budget.planned_monthly_savings",
            step,
            _present(draft, "planned_monthly_savings"),
        ),
        _field(
            "budget.ordinary_expense_budget",
            step,
            _present(draft, "ordinary_expense_budget"),
        ),
        _field(
            "budget.category_allocation_count",
            step,
            _present(draft, "category_allocations"),
        ),
    ]


def _field_snapshots(state: OnboardingState) -> list[_FieldSnapshot]:
    drafts = {stage.step: stage.draft for stage in state.steps}
    return [
        *_baseline_fields(drafts.get(OnboardingStep.BASELINE, {})),
        *_profile_fields(drafts.get(OnboardingStep.PROFILE, {})),
        *_accounts_fields(drafts.get(OnboardingStep.ACCOUNTS, {})),
        *_categories_fields(drafts.get(OnboardingStep.CATEGORIES, {})),
        *_budget_fields(drafts.get(OnboardingStep.BUDGET, {})),
    ]


def build_onboarding_form_progress(state: OnboardingState) -> dict[str, Any]:
    """Derive the animation target from the authoritative server drafts."""

    snapshots = _field_snapshots(state)
    stages = {stage.step: stage for stage in state.steps}
    current_field: str | None = None
    rows: list[dict[str, str]] = []

    for snapshot in snapshots:
        stage = stages.get(snapshot.step)
        stage_complete = bool(
            stage
            and stage.status
            in {OnboardingStageStatus.REVIEWED, OnboardingStageStatus.CONFIRMED}
        )
        if state.status == OnboardingStatus.COMPLETED or stage_complete:
            status: OnboardingFormFieldStatus = "completed"
        elif snapshot.step == state.current_step:
            if snapshot.complete:
                status = "completed"
            elif current_field is None:
                status = "current"
                current_field = snapshot.key
            else:
                status = "pending"
        else:
            status = "locked"
        rows.append(
            {
                "key": snapshot.key,
                "step": snapshot.step.value,
                "status": status,
            }
        )

    completed = sum(row["status"] == "completed" for row in rows)
    current_step_index = (
        ONBOARDING_STEP_ORDER.index(state.current_step)
        if state.current_step in ONBOARDING_STEP_ORDER
        else None
    )
    return {
        "current_field": current_field,
        "completed": completed,
        "total": len(rows),
        "current_step_index": current_step_index,
        "fields": rows,
    }
