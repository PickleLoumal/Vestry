"""Confirm-time validation for onboarding drafts.

Draft replacement intentionally accepts incomplete JSON so chat and inline editors can
save partial work.  This module is the single strict seam used immediately before a
stage is applied to ledger or memory services.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from vestry.application.services.installment_policy import (
    derive_first_due_date,
    scheduled_due_date,
    validate_installment_tenor,
)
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


class BaselineDraft(_DraftModel):
    reporting_currency: str = Field(min_length=3, max_length=3)
    preferred_name: str = Field(min_length=1, max_length=100)
    average_monthly_take_home_income: float = Field(ge=0)
    average_monthly_all_in_expenses: float = Field(ge=0)
    income_stability: Literal["stable", "somewhat_variable", "highly_variable"]
    expense_tag_percentages: dict[str, float]

    @model_validator(mode="after")
    def validate_tag_percentages(self) -> BaselineDraft:
        required = {
            "Fixed Expenses",
            "Daily Expenses",
            "Unexpected Expenses",
        }
        if set(self.expense_tag_percentages) != required:
            raise ValueError("expense tag percentages must use the canonical tags")
        if any(
            value < 0 or value > 100 for value in self.expense_tag_percentages.values()
        ):
            raise ValueError("expense tag percentages must be between 0 and 100")
        if abs(sum(self.expense_tag_percentages.values()) - 100) > 0.01:
            raise ValueError("expense tag percentages must total 100")
        return self


class ProfileDraft(_DraftModel):
    age_band: Literal["under_25", "25_34", "35_44", "45_54", "55_64", "65_plus"]
    employment_status: Literal[
        "employed",
        "self_employed",
        "freelance_contract",
        "student",
        "not_working",
        "retired",
    ]
    risk_posture: Literal["conservative", "balanced", "growth"]
    primary_financial_goal: str = Field(min_length=1, max_length=2000)
    recommendation_inputs_version: Literal[1] | None = None
    household_responsibilities: list[
        Literal[
            "dependent_children",
            "adult_dependents",
            "recurring_family_support",
            "pets",
        ]
    ] | None = None
    housing_status: Literal[
        "no_direct_cost",
        "rent",
        "own_with_mortgage",
        "own_outright",
        "other_shared",
    ] | None = None
    off_ledger_assets: list[
        Literal[
            "investment_portfolio",
            "income_property",
            "business_ownership",
            "retirement_pension",
        ]
    ] | None = None

    @model_validator(mode="after")
    def validate_recommendation_inputs(self) -> ProfileDraft:
        inputs = (
            self.household_responsibilities,
            self.housing_status,
            self.off_ledger_assets,
        )
        if self.recommendation_inputs_version == 1 and any(
            value is None for value in inputs
        ):
            raise ValueError(
                "versioned profile drafts must include household responsibilities, "
                "housing status, and off-ledger assets"
            )
        if self.household_responsibilities is None:
            self.household_responsibilities = []
        if self.housing_status is None:
            self.housing_status = "other_shared"
        if self.off_ledger_assets is None:
            self.off_ledger_assets = []
        return self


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


class LegacyAccountsDraft(_DraftModel):
    reporting_currency: str = Field(min_length=3, max_length=3)
    accounts: list[AccountDraft] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_accounts(self) -> LegacyAccountsDraft:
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


class CashAccountDraft(_DraftModel):
    draft_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    subtype: Literal["cash", "checking", "savings", "e_wallet"] | None = None
    currency_code: str = Field(min_length=3, max_length=3)
    balance: float


class CreditCardDraft(_DraftModel):
    draft_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    card_network: CardNetwork
    card_last4: str = Field(pattern=r"^\d{4}$")
    currency_code: str = Field(min_length=3, max_length=3)
    bank_total_exposure: float = Field(ge=0)
    credit_limit: float = Field(gt=0)
    statement_day: int = Field(ge=1, le=31)
    payment_due_day: int = Field(ge=1, le=31)
    repayment_behavior: Literal["full", "minimum", "custom"] | None = None
    apr: float | None = Field(default=None, ge=0, le=100)
    planned_monthly_payment: float | None = Field(default=None, gt=0)
    default_funding_cash_account_draft_id: str | None = Field(
        default=None,
        max_length=128,
    )

class InstallmentDraft(_DraftModel):
    draft_id: str = Field(min_length=1, max_length=128)
    credit_card_draft_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    original_total_repayment_amount: float = Field(gt=0)
    original_purchase_amount: float | None = Field(default=None, gt=0)
    fee_total: float | None = Field(default=None, ge=0)
    installments_total: int = Field(gt=0, le=600)
    installments_paid: int = Field(ge=0)
    first_due_date: date | None = None
    next_due_date: date

    @model_validator(mode="after")
    def validate_progress(self) -> InstallmentDraft:
        validate_installment_tenor(self.installments_total)
        if self.installments_paid >= self.installments_total:
            raise ValueError("an onboarding installment must have payments remaining")
        contract_total = Decimal(str(self.original_total_repayment_amount))
        principal = (
            Decimal(str(self.original_purchase_amount))
            if self.original_purchase_amount is not None
            else None
        )
        fee = Decimal(str(self.fee_total)) if self.fee_total is not None else None
        if principal is None and fee is None:
            principal, fee = contract_total, Decimal("0")
        elif principal is None:
            principal = contract_total - (fee or Decimal("0"))
        elif fee is None:
            fee = contract_total - principal
        if principal <= 0 or fee < 0 or principal + fee != contract_total:
            raise ValueError(
                "original total repayment must equal principal plus fee"
            )
        self.original_purchase_amount = float(principal)
        self.fee_total = float(fee)

        anchor = self.first_due_date or derive_first_due_date(
            next_due_date=self.next_due_date,
            frequency="monthly",
            installments_paid=self.installments_paid,
        )
        if scheduled_due_date(
            anchor_date=anchor,
            frequency="monthly",
            payment_number=self.installments_paid + 1,
        ) != self.next_due_date:
            raise ValueError(
                "next_due_date must follow first_due_date and installments_paid"
            )
        self.first_due_date = anchor
        return self

    def to_application_payload(self) -> dict[str, Any]:
        installment_amount = (
            self.original_total_repayment_amount / self.installments_total
        )
        return {
            **self.model_dump(mode="json"),
            "installment_amount": installment_amount,
            "remaining_amount": installment_amount
            * (self.installments_total - self.installments_paid),
        }


class SubscriptionDraft(_DraftModel):
    draft_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    amount: float = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    frequency: Literal["weekly", "monthly", "quarterly", "yearly"] = "monthly"
    billing_anchor_date: date
    account_draft_id: str = Field(min_length=1, max_length=128)
    source_url: str | None = Field(default=None, max_length=2000)
    auto_post: bool = False


class AccountsDraft(_DraftModel):
    cash_accounts: list[CashAccountDraft] = Field(min_length=1)
    has_credit_cards: bool
    credit_cards: list[CreditCardDraft] = Field(default_factory=list)
    installments: list[InstallmentDraft] = Field(default_factory=list)
    has_subscriptions: bool = False
    subscriptions: list[SubscriptionDraft] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_accounts(self) -> AccountsDraft:
        all_rows = [
            *self.cash_accounts,
            *self.credit_cards,
            *self.installments,
            *self.subscriptions,
        ]
        draft_ids = [row.draft_id for row in all_rows]
        if len(draft_ids) != len(set(draft_ids)):
            raise ValueError("account and installment draft_id values must be unique")
        names = [row.name.strip().casefold() for row in self.cash_accounts]
        names += [row.name.strip().casefold() for row in self.credit_cards]
        if len(names) != len(set(names)):
            raise ValueError("account names must be unique")
        if self.has_credit_cards != bool(self.credit_cards):
            raise ValueError("has_credit_cards must match the credit card list")
        if self.has_subscriptions != bool(self.subscriptions):
            raise ValueError("has_subscriptions must match the subscription list")
        cash_ids = {row.draft_id for row in self.cash_accounts}
        card_ids = {row.draft_id for row in self.credit_cards}
        account_ids = cash_ids | card_ids
        for card in self.credit_cards:
            funding = card.default_funding_cash_account_draft_id
            if funding is not None and funding not in cash_ids:
                raise ValueError(
                    "default funding account must reference a cash account"
                )
        for installment in self.installments:
            if installment.credit_card_draft_id not in card_ids:
                raise ValueError("installment must reference an onboarding credit card")
        for subscription in self.subscriptions:
            if subscription.account_draft_id not in account_ids:
                raise ValueError("subscription must reference an onboarding account")
        return self

    def to_application_payload(self) -> dict[str, Any]:
        return {
            "cash_accounts": [
                row.model_dump(mode="json") for row in self.cash_accounts
            ],
            "has_credit_cards": self.has_credit_cards,
            "credit_cards": [row.model_dump(mode="json") for row in self.credit_cards],
            "installments": [row.to_application_payload() for row in self.installments],
            "has_subscriptions": self.has_subscriptions,
            "subscriptions": [
                row.model_dump(mode="json") for row in self.subscriptions
            ],
        }


class CategoryDraft(_DraftModel):
    draft_id: str = Field(min_length=1, max_length=128)
    semantic_id: str | None = Field(default=None, min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    category_type: Literal["income", "expense"] = "expense"
    parent_draft_id: str | None = Field(default=None, max_length=128)
    notes: str | None = None
    icon_key: str | None = Field(default=None, max_length=64)


class CategoriesDraft(_DraftModel):
    hierarchy_mode: Literal["single", "multi"] = "multi"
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


class OnboardingBudgetAllocationDraft(_DraftModel):
    category_draft_id: str = Field(min_length=1, max_length=128)
    amount: float = Field(ge=0)


class OnboardingBudgetDraft(_DraftModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    currency: str = Field(min_length=3, max_length=3)
    planned_monthly_savings: float = Field(ge=0)
    ordinary_expense_budget: float = Field(ge=0)
    category_allocations: list[OnboardingBudgetAllocationDraft] = Field(min_length=1)
    tag_allocations: list[BudgetTagAllocationDraft] = Field(min_length=3, max_length=3)
    negative_cash_flow_confirmed: bool = False

    @model_validator(mode="after")
    def validate_closed_allocations(self) -> OnboardingBudgetDraft:
        category_ids = [row.category_draft_id for row in self.category_allocations]
        if len(category_ids) != len(set(category_ids)):
            raise ValueError("category allocation IDs must be unique")
        tags = [row.tag for row in self.tag_allocations]
        if len(tags) != len(set(tags)):
            raise ValueError("tag allocation tags must be unique")
        if set(tags) != {
            "Fixed Expenses",
            "Daily Expenses",
            "Unexpected Expenses",
        }:
            raise ValueError("tag allocations must use the three canonical tags")
        category_total = sum(row.amount for row in self.category_allocations)
        tag_total = sum(row.amount for row in self.tag_allocations)
        if abs(category_total - self.ordinary_expense_budget) > 0.01:
            raise ValueError("category allocations must close to the ordinary budget")
        if abs(tag_total - self.ordinary_expense_budget) > 0.01:
            raise ValueError("tag allocations must close to the ordinary budget")
        return self


_MODEL_BY_STEP: dict[OnboardingStep, type[_DraftModel]] = {
    OnboardingStep.BASELINE: BaselineDraft,
    OnboardingStep.PROFILE: ProfileDraft,
    OnboardingStep.PROFILE_GOALS: ProfileGoalsDraft,
    OnboardingStep.ACCOUNTS: AccountsDraft,
    OnboardingStep.CATEGORIES: CategoriesDraft,
    OnboardingStep.BUDGET: OnboardingBudgetDraft,
    OnboardingStep.REVIEW: _DraftModel,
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
    if isinstance(validated, ProfileGoalsDraft | AccountsDraft | LegacyAccountsDraft):
        return validated.to_application_payload()
    return validated.model_dump(mode="json")
