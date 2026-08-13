"""Authenticated AI token usage reporting."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from vestry.infrastructure.ai_usage import (
    AI_USAGE_DEFAULT_PAGE_SIZE,
    AI_USAGE_PAGE_SIZES,
    load_ai_usage_summary,
)
from vestry.presentation.dependencies import CurrentUser, get_current_user

router = APIRouter(prefix="/ai/usage", tags=["AI Usage"])

UsageRange = Literal["7d", "30d", "90d", "all"]
UsagePageSize = Literal[25, 50, 100, 200]


class _UsageModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AiUsageTotals(_UsageModel):
    requests: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    shadow_credit_microcredits: int = Field(default=0, ge=0)
    shadow_cost_usd_ticks: int = Field(default=0, ge=0)
    glm_credit_microcredits: int = Field(default=0, ge=0)
    voyage_credit_microcredits: int = Field(default=0, ge=0)
    deepseek_credit_microcredits: int = Field(default=0, ge=0)


class AiUsageDailyPoint(AiUsageTotals):
    date: str


class AiUsageMetricComparison(_UsageModel):
    percent: float | None = Field(default=None, ge=0)
    direction: Literal["up", "down", "flat"] | None = None


class AiUsageComparison(_UsageModel):
    start_date: str | None = None
    end_date: str | None = None
    requests: AiUsageMetricComparison
    total_tokens: AiUsageMetricComparison
    shadow_credit_microcredits: AiUsageMetricComparison
    shadow_cost_usd_ticks: AiUsageMetricComparison


class AiUsageRecentRow(_UsageModel):
    id: UUID
    created_at: str
    scenario: str
    provider: str
    provider_request_id: str | None = None
    model: str
    model_label: str
    reasoning_effort: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cost_usd_ticks: int | None = Field(default=None, ge=0)
    cost_source: Literal["actual", "estimated"] | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    run_id: str | None = None
    session_id: str | None = None
    credit_receipt_id: UUID | None = None
    credit_microcredits: int | None = Field(default=None, ge=0)
    usage_kind: Literal["inference", "embedding"] | None = None
    input_type: Literal["query", "document"] | None = None
    credit_pricing_version: str | None = None
    provider_pricing_version: str | None = None
    billing_scope: Literal["user", "platform"] | None = None


class AiUsageResponse(_UsageModel):
    range: UsageRange | None = None
    start_date: str | None = None
    end_date: str | None = None
    totals: AiUsageTotals
    comparison: AiUsageComparison
    daily: list[AiUsageDailyPoint]
    recent: list[AiUsageRecentRow]
    recent_total: int = Field(default=0, ge=0)
    page: int = Field(default=1, ge=1)
    page_size: UsagePageSize = AI_USAGE_DEFAULT_PAGE_SIZE


@router.get("", response_model=AiUsageResponse)
async def get_ai_usage(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    selected_range: Annotated[UsageRange | None, Query(alias="range")] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query()] = AI_USAGE_DEFAULT_PAGE_SIZE,
) -> AiUsageResponse:
    if page_size not in AI_USAGE_PAGE_SIZES:
        page_size = AI_USAGE_DEFAULT_PAGE_SIZE
    payload = await load_ai_usage_summary(
        user_id=current_user.actor,
        selected_range=selected_range,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )
    return AiUsageResponse.model_validate(payload)
