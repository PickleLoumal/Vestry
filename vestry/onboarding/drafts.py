"""Confirm-time validation for onboarding drafts.

Draft replacement intentionally accepts incomplete JSON so chat and inline editors can
save partial work.  This module is the single strict seam used immediately before a
stage is applied to ledger or memory services.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from vestry.onboarding.errors import InvalidStageDraftError
from vestry.onboarding.models import OnboardingStep
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountSubtype,
    CardNetwork,
    CreditCardProfileInput,
)
from vestry.presentation.schemas.goals import (
    GoalCreateRequest,
    GoalGuardrail,
    GoalMetricTarget,
    GoalPriority,
    GoalStatus,
)


class _DraftModel(BaseModel):
    # Draft writes are whole-document replacements and may contain newer UI/AI
    # fields. Confirm-time validation owns the known application contract while
    # tolerating and preserving forward-compatible draft data.
    model_config = ConfigDict(strict=False, extra="allow")


class ProfilePreferencesDraft(_DraftModel):
    language: str = Field(
        min_length=2,
        max_length=32,
        pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$",
    )
    tone: Literal["concise", "balanced", "coach"]
    explanation_depth: Literal["brief", "standard", "deep"]
    risk_posture: Literal["conservative", "balanced", "growth"]
    notes: str | None = Field(default=None, max_length=2000)


class GoalDraft(_DraftModel):
    draft_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    priority: GoalPriority = GoalPriority.STANDARD
    primary_metric: GoalMetricTarget
    guardrails: list[GoalGuardrail] = Field(default_factory=list)
    target_date: date | None = None
    rationale: str | None = Field(default=None, max_length=2000)


class ProfileGoalsDraft(_DraftModel):
    preferences: ProfilePreferencesDraft
    goals: list[GoalDraft] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def unique_draft_ids(self) -> ProfileGoalsDraft:
        ids = [goal.draft_id for goal in self.goals]
        if len(ids) != len(set(ids)):
            raise ValueError("goal draft_id values must be unique")
        return self

    def to_application_payload(self) -> dict[str, Any]:
        goals: list[dict[str, Any]] = []
        for goal in self.goals:
            metadata: dict[str, Any] = {"onboarding_draft_id": goal.draft_id}
            if goal.rationale:
                metadata["rationale"] = goal.rationale
            payload = GoalCreateRequest(
                title=goal.title,
                status=GoalStatus.ACTIVE,
                priority=goal.priority,
                primary_metric=goal.primary_metric,
                guardrails=goal.guardrails,
                target_date=goal.target_date,
                metadata=metadata,
            )
            goals.append(payload.model_dump(mode="json"))
        return {
            "preferences": self.preferences.model_dump(mode="json"),
            "goals": goals,
        }


class AccountDraft(_DraftModel):
    draft_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    account_type: Literal["asset", "liability"] = "asset"
    subtype: AccountSubtype | None = None
    currency_code: str = Field(min_length=3, max_length=3)
    opening_balance: float = 0.0
    include_net_worth: bool = True
    notes: str | None = None
    card_network: CardNetwork = "generic"
    card_last4: str | None = None
    credit_card: CreditCardProfileInput | None = None

    def to_application_payload(self) -> dict[str, Any]:
        raw = self.model_dump(exclude={"draft_id"})
        if self.subtype in {"credit_card", "loan", "line_of_credit"}:
            raw["account_type"] = "liability"
        validated = AccountCreateRequest.model_validate(raw)
        return {
            "draft_id": self.draft_id,
            **validated.model_dump(mode="json", exclude={"seed_statement"}),
        }


class AccountsDraft(_DraftModel):
    reporting_currency: str = Field(min_length=3, max_length=3)
    accounts: list[AccountDraft] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_accounts(self) -> AccountsDraft:
        draft_ids = [account.draft_id for account in self.accounts]
        if len(draft_ids) != len(set(draft_ids)):
            raise ValueError("account draft_id values must be unique")
        names = [account.name.strip().casefold() for account in self.accounts]
        if len(names) != len(set(names)):
            raise ValueError("account names must be unique")
        return self

    def to_application_payload(self) -> dict[str, Any]:
        return {
            "reporting_currency": self.reporting_currency.upper(),
            "accounts": [account.to_application_payload() for account in self.accounts],
        }


class CategoryDraft(_DraftModel):
    draft_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    category_type: Literal["income", "expense"] = "expense"
    parent_draft_id: str | None = Field(default=None, max_length=128)
    notes: str | None = None
    icon_key: str | None = Field(default=None, max_length=64)


class CategoriesDraft(_DraftModel):
    categories: list[CategoryDraft] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_tree(self) -> CategoriesDraft:
        by_id = {category.draft_id: category for category in self.categories}
        if len(by_id) != len(self.categories):
            raise ValueError("category draft_id values must be unique")
        identities: set[tuple[str, str | None, str]] = set()
        for category in self.categories:
            parent = (
                by_id.get(category.parent_draft_id)
                if category.parent_draft_id
                else None
            )
            if category.parent_draft_id and parent is None:
                raise ValueError(
                    f"unknown parent_draft_id {category.parent_draft_id!r}"
                )
            if parent is not None and parent.category_type != category.category_type:
                raise ValueError("parent and child category types must match")
            identity = (
                category.category_type,
                category.parent_draft_id,
                category.name.strip().casefold(),
            )
            if identity in identities:
                raise ValueError("category names must be unique within the same parent")
            identities.add(identity)
        for category in self.categories:
            seen = {category.draft_id}
            parent_id = category.parent_draft_id
            while parent_id is not None:
                if parent_id in seen:
                    raise ValueError("category hierarchy must not contain a cycle")
                seen.add(parent_id)
                parent_id = by_id[parent_id].parent_draft_id
        return self


class BudgetAllocationDraft(_DraftModel):
    category_id: str = Field(min_length=1)
    amount: float = Field(ge=0)


class BudgetTagAllocationDraft(_DraftModel):
    tag: str = Field(min_length=1)
    amount: float = Field(ge=0)


class BudgetDraft(_DraftModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    scope: Literal["from_month"] = "from_month"
    currency: str = Field(min_length=3, max_length=3)
    net_monthly_income: float = Field(ge=0)
    fixed_monthly_expenses: float = Field(ge=0)
    savings_target_amount: float | None = Field(default=None, ge=0)
    total_amount: float = Field(ge=0)
    allocations: list[BudgetAllocationDraft] = Field(default_factory=list)
    tag_allocations: list[BudgetTagAllocationDraft] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_totals(self) -> BudgetDraft:
        if sum(item.amount for item in self.allocations) > self.total_amount:
            raise ValueError("category allocations cannot exceed total_amount")
        category_ids = [item.category_id for item in self.allocations]
        if len(category_ids) != len(set(category_ids)):
            raise ValueError("category allocation category_id values must be unique")
        if sum(item.amount for item in self.tag_allocations) > self.total_amount:
            raise ValueError("tag allocations cannot exceed total_amount")
        tags = [item.tag for item in self.tag_allocations]
        if len(tags) != len(set(tags)):
            raise ValueError("tag allocation tags must be unique")
        required_tags = {
            "Fixed Expenses",
            "Daily Expenses",
            "Unexpected Expenses",
        }
        if set(tags) != required_tags:
            raise ValueError(
                "tag allocations must include the three canonical budget tags"
            )
        return self


_MODEL_BY_STEP: dict[OnboardingStep, type[_DraftModel]] = {
    OnboardingStep.PROFILE_GOALS: ProfileGoalsDraft,
    OnboardingStep.ACCOUNTS: AccountsDraft,
    OnboardingStep.CATEGORIES: CategoriesDraft,
    OnboardingStep.BUDGET: BudgetDraft,
}


def validate_stage_draft(
    step: OnboardingStep,
    draft: dict[str, Any],
) -> dict[str, Any]:
    try:
        validated = _MODEL_BY_STEP[step].model_validate(draft)
    except ValidationError as exc:
        raise InvalidStageDraftError(
            "Onboarding stage draft is incomplete or invalid",
            errors=exc.errors(include_url=False, include_context=False),
        ) from exc
    if isinstance(validated, ProfileGoalsDraft | AccountsDraft):
        return validated.to_application_payload()
    return validated.model_dump(mode="json")
