"""Authenticated AI token usage reporting."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from vestry.infrastructure.ai_usage import load_ai_usage_summary
from vestry.presentation.dependencies import CurrentUser, get_current_user

router = APIRouter(prefix="/ai/usage", tags=["AI Usage"])

UsageRange = Literal["7d", "30d", "90d", "all"]


class _UsageModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AiUsageTotals(_UsageModel):
    requests: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class AiUsageDailyPoint(AiUsageTotals):
    date: str


class AiUsageRecentRow(_UsageModel):
    id: UUID
    created_at: str
    scenario: str
    provider: str
    model: str
    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cost_usd_ticks: int | None = Field(default=None, ge=0)
    cost_source: Literal["actual", "estimated"] | None = None
    duration_ms: int | None = Field(default=None, ge=0)


class AiUsageResponse(_UsageModel):
    range: UsageRange
    start_date: str | None = None
    totals: AiUsageTotals
    daily: list[AiUsageDailyPoint]
    recent: list[AiUsageRecentRow]


@router.get("", response_model=AiUsageResponse)
async def get_ai_usage(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    selected_range: Annotated[UsageRange, Query(alias="range")] = "30d",
) -> AiUsageResponse:
    payload = await load_ai_usage_summary(
        user_id=current_user.actor,
        selected_range=selected_range,
    )
    return AiUsageResponse.model_validate(payload)
