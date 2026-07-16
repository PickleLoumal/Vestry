"""Goal schemas for AI-quantified financial guardrails."""

from __future__ import annotations

from datetime import date as date_type
from datetime import datetime
from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.ledger.currencies import normalize_currency_code


class GoalKind(StrEnum):
    QUANTIFIED = "quantified"
    SAVINGS = "savings"


class GoalFundingMode(StrEnum):
    EXISTING = "existing"
    VIRTUAL = "virtual"


class GoalFundsDirection(StrEnum):
    CONTRIBUTION = "contribution"
    RELEASE = "release"


class GoalStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class GoalPriority(StrEnum):
    CRITICAL = "critical"
    STANDARD = "standard"
    ASPIRATIONAL = "aspirational"


class GoalScopeType(StrEnum):
    LEDGER = "ledger"
    ACCOUNT = "account"
    CATEGORY = "category"
    TAG = "tag"


class GoalMetricOperator(StrEnum):
    GTE = "gte"
    LTE = "lte"
    EQ = "eq"


class GoalMetricTarget(BaseModel):
    """A metric threshold resolved from Quant/deepscan output."""

    model_config = ConfigDict(strict=False)

    metric_id: str = Field(min_length=1, max_length=128)
    operator: GoalMetricOperator = GoalMetricOperator.GTE
    target_value: float
    unit: str | None = Field(default=None, max_length=64)
    label: str | None = Field(default=None, max_length=255)


class GoalGuardrail(GoalMetricTarget):
    """Secondary diagnostic or guardrail metric for a goal."""

    enabled: bool = True


class GoalInitialContribution(BaseModel):
    """Optional first posted transfer into a newly-created virtual Goal account."""

    model_config = ConfigDict(strict=False)

    source_account_id: str = Field(min_length=1, max_length=128)
    amount: float = Field(gt=0)
    settled_amount: float | None = Field(default=None, gt=0)
    executed_fx_rate: float | None = Field(default=None, gt=0)
    fx_fee_amount: float | None = Field(default=None, ge=0)
    fx_fee_currency: str | None = Field(default=None, min_length=3, max_length=3)

    @model_validator(mode="after")
    def _validate_fx_fee(self) -> Self:
        amount_is_set = self.fx_fee_amount is not None
        currency_is_set = self.fx_fee_currency is not None
        if amount_is_set != currency_is_set:
            raise ValueError(
                "fx_fee_amount and fx_fee_currency must be provided together"
            )
        if self.fx_fee_currency is not None:
            self.fx_fee_currency = normalize_currency_code(self.fx_fee_currency)
        return self


class GoalSavingsProfile(BaseModel):
    """Creation contract for an account-backed savings Goal."""

    model_config = ConfigDict(strict=False)

    funding_mode: GoalFundingMode
    existing_account_id: str | None = Field(default=None, max_length=128)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    target_amount: float | None = Field(default=None, gt=0)
    initial_contribution: GoalInitialContribution | None = None

    @model_validator(mode="after")
    def _validate_funding_mode(self) -> Self:
        if self.funding_mode == GoalFundingMode.EXISTING:
            if not (self.existing_account_id or "").strip():
                raise ValueError("existing_account_id is required for existing funding")
            if self.currency is not None:
                raise ValueError(
                    "currency is inherited from an existing funding account"
                )
            if self.initial_contribution is not None:
                raise ValueError(
                    "existing funding cannot include an initial contribution"
                )
            return self

        if self.existing_account_id is not None:
            raise ValueError("existing_account_id is not valid for virtual funding")
        if self.currency is None:
            raise ValueError("currency is required for virtual funding")
        self.currency = normalize_currency_code(self.currency)
        return self


class GoalSavingsUpdate(BaseModel):
    model_config = ConfigDict(strict=False)

    target_amount: float | None = Field(default=None, gt=0)


class GoalFundingAccountResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    id: str
    name: str
    currency_code: str
    is_virtual: bool
    current_balance: float


class GoalFundingSourceResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    source_id: str
    account_id: str | None = None
    account_name: str
    contributed_amount: float
    outstanding_amount: float


class GoalSavingsResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    funding_mode: GoalFundingMode
    funding_account: GoalFundingAccountResponse
    target_amount: float | None = None
    current_amount: float
    percentage: float | None = None
    funded: bool = False
    source_breakdown: list[GoalFundingSourceResponse] = Field(default_factory=list)


class GoalCreateRequest(BaseModel):
    """Request body for creating a quantified goal draft or active guardrail."""

    model_config = ConfigDict(strict=False)

    title: str = Field(min_length=1, max_length=255)
    kind: GoalKind = GoalKind.QUANTIFIED
    template_id: str = Field(min_length=1, max_length=128)
    status: GoalStatus = GoalStatus.DRAFT
    priority: GoalPriority = GoalPriority.STANDARD
    scope_type: GoalScopeType = GoalScopeType.LEDGER
    scope_ref_id: str | None = Field(default=None, max_length=128)
    scope_value: str | None = Field(default=None, max_length=255)
    primary_metric: GoalMetricTarget | None = None
    guardrails: list[GoalGuardrail] = Field(default_factory=list)
    target_date: date_type | None = None
    savings: GoalSavingsProfile | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _default_template_id(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if str(data.get("template_id") or "").strip():
            return data
        normalized = dict(data)
        normalized["template_id"] = _derive_goal_template_id(normalized)
        return normalized

    @model_validator(mode="after")
    def _validate_goal_shape(self) -> Self:
        if (
            self.kind == GoalKind.QUANTIFIED
            and self.status == GoalStatus.ACTIVE
            and self.primary_metric is None
        ):
            raise ValueError("primary_metric is required before activating a goal")
        if self.kind == GoalKind.QUANTIFIED and self.savings is not None:
            raise ValueError("savings configuration requires kind='savings'")
        if self.kind == GoalKind.SAVINGS:
            if self.savings is None:
                raise ValueError("savings configuration is required for a savings goal")
            if self.status == GoalStatus.ARCHIVED:
                raise ValueError("a savings goal cannot be created as archived")
            if self.primary_metric is not None or self.guardrails:
                raise ValueError(
                    "savings goals derive progress from their funding account"
                )
        if (
            self.scope_type
            in {
                GoalScopeType.ACCOUNT,
                GoalScopeType.CATEGORY,
            }
            and not (self.scope_ref_id or "").strip()
        ):
            raise ValueError("scope_ref_id is required for bound goal scopes")
        if (
            self.scope_type == GoalScopeType.TAG
            and not (self.scope_value or "").strip()
        ):
            raise ValueError("scope_value is required for tag-scoped goals")
        return self


def _derive_goal_template_id(payload: dict[str, Any]) -> str:
    if str(payload.get("kind") or "") == GoalKind.SAVINGS:
        return "savings_goal"
    primary_metric = payload.get("primary_metric")
    metric_id = ""
    if isinstance(primary_metric, dict):
        metric_id = str(primary_metric.get("metric_id") or "")
    searchable = " ".join(
        part.lower()
        for part in (
            metric_id,
            str(payload.get("title") or ""),
            str(payload.get("scope_type") or ""),
        )
        if part
    )
    if "runway" in searchable:
        return "runway_cash_reserve"
    if "liquid" in searchable or "cash" in searchable:
        return "liquidity_reserve"
    if "savings_rate" in searchable or "saving" in searchable:
        return "savings_rate_target"
    if (
        "budget" in searchable
        or "spend" in searchable
        or "expense" in searchable
        or "utilization" in searchable
    ):
        return "budget_spending_cap"
    if "debt" in searchable:
        return "debt_reduction"
    if "net_worth" in searchable or "net worth" in searchable:
        return "net_worth_target"
    return "custom_quantified_goal"


class GoalUpdateRequest(BaseModel):
    """Request body for manual edits to an existing goal."""

    model_config = ConfigDict(strict=False)

    title: str | None = Field(default=None, min_length=1, max_length=255)
    status: GoalStatus | None = None
    priority: GoalPriority | None = None
    scope_type: GoalScopeType | None = None
    scope_ref_id: str | None = Field(default=None, max_length=128)
    scope_value: str | None = Field(default=None, max_length=255)
    primary_metric: GoalMetricTarget | None = None
    guardrails: list[GoalGuardrail] | None = None
    target_date: date_type | None = None
    savings: GoalSavingsUpdate | None = None
    metadata: dict[str, Any] | None = None

    def to_patch(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True, mode="json")


class GoalResponse(BaseModel):
    """API projection of a goal definition."""

    model_config = ConfigDict(strict=False)

    id: str
    title: str
    kind: GoalKind = GoalKind.QUANTIFIED
    template_id: str
    status: GoalStatus
    priority: GoalPriority
    scope_type: GoalScopeType
    scope_ref_id: str | None = None
    scope_value: str | None = None
    primary_metric: GoalMetricTarget | None = None
    guardrails: list[GoalGuardrail] = Field(default_factory=list)
    target_date: date_type | None = None
    savings: GoalSavingsResponse | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    latest_snapshot: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class GoalListResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    goals: list[GoalResponse]
    total: int


class GoalMutationResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    success: bool
    goal: GoalResponse | None = None
    message: str


class GoalContributionRequest(GoalInitialContribution):
    idempotency_key: str = Field(min_length=8, max_length=255)


class GoalContributionPreviewRequest(BaseModel):
    """Quote a transfer from a real account into a savings Goal account."""

    model_config = ConfigDict(strict=False)

    source_account_id: str = Field(min_length=1, max_length=128)
    amount: float = Field(
        gt=0,
        description="Amount debited from the source account, in its currency.",
    )


class GoalReleaseRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    destination_account_id: str = Field(min_length=1, max_length=128)
    amount: float = Field(gt=0)
    settled_amount: float | None = Field(default=None, gt=0)
    executed_fx_rate: float | None = Field(default=None, gt=0)
    fx_fee_amount: float | None = Field(default=None, ge=0)
    fx_fee_currency: str | None = Field(default=None, min_length=3, max_length=3)
    idempotency_key: str = Field(min_length=8, max_length=255)

    @model_validator(mode="after")
    def _validate_fx_fee(self) -> Self:
        amount_is_set = self.fx_fee_amount is not None
        currency_is_set = self.fx_fee_currency is not None
        if amount_is_set != currency_is_set:
            raise ValueError(
                "fx_fee_amount and fx_fee_currency must be provided together"
            )
        if self.fx_fee_currency is not None:
            self.fx_fee_currency = normalize_currency_code(self.fx_fee_currency)
        return self


class GoalReleasePreviewRequest(BaseModel):
    """Quote a transfer from a savings Goal account into a real account."""

    model_config = ConfigDict(strict=False)

    destination_account_id: str = Field(min_length=1, max_length=128)
    amount: float = Field(
        gt=0,
        description="Amount debited from the Goal account, in its currency.",
    )


class GoalFundsPreviewResponse(BaseModel):
    """System FX quote used to populate, but not lock, transfer confirmation."""

    model_config = ConfigDict(strict=False)

    direction: GoalFundsDirection
    source_account_id: str
    source_account_name: str
    source_currency: str
    destination_account_id: str
    destination_account_name: str
    destination_currency: str
    source_amount: float
    system_fx_rate: float = Field(
        gt=0,
        description=(
            "System reference quote from source to destination currency. "
            "The confirmation request may override executed_fx_rate and settled_amount."
        ),
    )
    estimated_settled_amount: float = Field(
        gt=0,
        description=(
            "Estimated destination credit. Send this or the actual received amount "
            "as settled_amount when confirming a cross-currency transfer."
        ),
    )
    is_cross_currency: bool
    requires_settlement_confirmation: bool = Field(
        description=(
            "True when confirmation must include settled_amount; the user may replace "
            "the estimate with the bank's actual received amount."
        )
    )
    rate_source: str


class GoalFundsMutationResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    success: bool
    goal: GoalResponse
    transaction: dict[str, Any]
    message: str


class GoalArchiveFxOverride(BaseModel):
    """Bank-confirmed settlement for one source-return leg."""

    model_config = ConfigDict(strict=False)

    settled_amount: float | None = Field(default=None, gt=0)
    executed_fx_rate: float | None = Field(default=None, gt=0)


class GoalArchivePreviewRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    replacement_account_ids: dict[str, str] = Field(default_factory=dict)


class GoalArchiveReturnLegResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    source_id: str
    original_account_id: str | None = None
    original_account_name: str
    destination_account_id: str | None = None
    destination_account_name: str | None = None
    source_amount: float
    source_currency: str
    destination_currency: str | None = None
    system_fx_rate: float | None = Field(default=None, gt=0)
    estimated_settled_amount: float | None = Field(default=None, gt=0)
    is_cross_currency: bool = False
    requires_replacement: bool = False


class GoalArchivePreviewResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    funding_mode: GoalFundingMode
    current_amount: float
    currency: str
    can_archive: bool
    return_legs: list[GoalArchiveReturnLegResponse] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)


class GoalArchiveRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    replacement_account_ids: dict[str, str] = Field(default_factory=dict)
    fx_overrides: dict[str, GoalArchiveFxOverride] = Field(default_factory=dict)


class GoalEvaluationSnapshotResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    id: str
    goal_id: str
    evaluated_at: datetime
    primary_metric_value: dict[str, Any] = Field(default_factory=dict)
    guardrail_values: list[dict[str, Any]] = Field(default_factory=list)
    health_score: float | None = None
    status: str
    blockers: list[dict[str, Any]] = Field(default_factory=list)
    quant_meta: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class GoalEvaluationResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    snapshots: list[GoalEvaluationSnapshotResponse]
    total: int
