"""Goal schemas for AI-quantified financial guardrails."""

from __future__ import annotations

from datetime import date as date_type
from datetime import datetime
from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    PIGGY_BANK = "piggy_bank"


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


class GoalCreateRequest(BaseModel):
    """Request body for creating a quantified goal draft or active guardrail."""

    model_config = ConfigDict(strict=False)

    title: str = Field(min_length=1, max_length=255)
    template_id: str = Field(min_length=1, max_length=128)
    status: GoalStatus = GoalStatus.DRAFT
    priority: GoalPriority = GoalPriority.STANDARD
    scope_type: GoalScopeType = GoalScopeType.LEDGER
    scope_ref_id: str | None = Field(default=None, max_length=128)
    scope_value: str | None = Field(default=None, max_length=255)
    primary_metric: GoalMetricTarget | None = None
    guardrails: list[GoalGuardrail] = Field(default_factory=list)
    target_date: date_type | None = None
    linked_piggy_bank_id: str | None = Field(default=None, max_length=128)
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
        if self.status == GoalStatus.ACTIVE and self.primary_metric is None:
            raise ValueError("primary_metric is required before activating a goal")
        if self.scope_type in {
            GoalScopeType.ACCOUNT,
            GoalScopeType.CATEGORY,
            GoalScopeType.PIGGY_BANK,
        } and not (self.scope_ref_id or "").strip():
            raise ValueError("scope_ref_id is required for bound goal scopes")
        if (
            self.scope_type == GoalScopeType.TAG
            and not (self.scope_value or "").strip()
        ):
            raise ValueError("scope_value is required for tag-scoped goals")
        return self


def _derive_goal_template_id(payload: dict[str, Any]) -> str:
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
    linked_piggy_bank_id: str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] | None = None

    def to_patch(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True, mode="json")


class GoalResponse(BaseModel):
    """API projection of a goal definition."""

    model_config = ConfigDict(strict=False)

    id: str
    title: str
    template_id: str
    status: GoalStatus
    priority: GoalPriority
    scope_type: GoalScopeType
    scope_ref_id: str | None = None
    scope_value: str | None = None
    primary_metric: GoalMetricTarget | None = None
    guardrails: list[GoalGuardrail] = Field(default_factory=list)
    target_date: date_type | None = None
    linked_piggy_bank_id: str | None = None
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
