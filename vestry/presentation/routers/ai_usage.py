"""Authenticated AI token usage reporting."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from vestry.domain.fx import MissingFxRatesError
from vestry.infrastructure.ai_usage import (
    AI_USAGE_DEFAULT_PAGE_SIZE,
    AI_USAGE_PAGE_SIZES,
    load_ai_session_token_totals,
    load_ai_token_activity,
    load_ai_token_totals,
    load_ai_usage_summary,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_market_data_engine,
)

router = APIRouter(prefix="/ai/usage", tags=["AI Usage"])

UsageRange = Literal["7d", "30d", "90d", "all"]
UsagePageSize = Literal[25, 50, 100, 200]


class _UsageModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AiUsageTotals(_UsageModel):
    requests: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    cached_input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    reasoning_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cost_usd_ticks: int = Field(ge=0)
    costed_requests: int = Field(ge=0)
    actual_cost_usd_ticks: int = Field(default=0, ge=0)
    estimated_cost_usd_ticks: int = Field(default=0, ge=0)
    actual_cost_requests: int = Field(default=0, ge=0)
    estimated_cost_requests: int = Field(default=0, ge=0)
    missing_cost_requests: int = Field(default=0, ge=0)
    shadow_credit_microcredits: int = Field(ge=0)
    shadow_cost_usd_ticks: int = Field(ge=0)
    glm_credit_microcredits: int = Field(ge=0)
    voyage_credit_microcredits: int = Field(ge=0)
    deepseek_credit_microcredits: int = Field(ge=0)


class AiUsageDailyPoint(AiUsageTotals):
    date: str


class AiUsageModelBreakdown(AiUsageTotals):
    provider: str
    model: str
    model_label: str
    reasoning_effort: str | None = None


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


class AiUsageRecentGroup(_UsageModel):
    id: UUID
    created_at: str
    first_created_at: str
    scenario: str
    provider: str
    model: str
    model_label: str
    reasoning_effort: str | None = None
    run_id: str | None = None
    session_id: str | None = None
    input_tokens: int = Field(ge=0)
    cached_input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    reasoning_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cost_usd_ticks: int | None = Field(ge=0)
    missing_cost_requests: int = Field(ge=0)
    request_count: int = Field(ge=1)
    requests: list[AiUsageRecentRow]


class AiUsageResponse(_UsageModel):
    monthly_token_limit: int = Field(gt=0)
    range: UsageRange | None = None
    start_date: str | None = None
    end_date: str | None = None
    timezone: str
    available_months: list[str]
    totals: AiUsageTotals
    comparison: AiUsageComparison
    daily: list[AiUsageDailyPoint]
    models: list[AiUsageModelBreakdown]
    recent: list[AiUsageRecentGroup]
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
    from vestry.config import get_settings

    return AiUsageResponse.model_validate(
        {**payload, "monthly_token_limit": get_settings().account_monthly_token_limit}
    )


class AiUsageTokenTotals(_UsageModel):
    monthly_token_limit: int = Field(gt=0)
    start_date: date
    end_date: date
    timezone: str
    total_tokens: int = Field(ge=0)


@router.get("/tokens", response_model=AiUsageTokenTotals)
async def get_ai_token_totals(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    start_date: Annotated[date, Query()],
    end_date: Annotated[date, Query()],
) -> AiUsageTokenTotals:
    from vestry.config import get_settings

    payload = await load_ai_token_totals(
        user_id=current_user.actor, start_date=start_date, end_date=end_date
    )
    return AiUsageTokenTotals.model_validate(
        {**payload, "monthly_token_limit": get_settings().account_monthly_token_limit}
    )


class AiSessionTokenTotals(_UsageModel):
    total_tokens: int = Field(ge=0)


@router.get("/sessions/{session_id}/tokens", response_model=AiSessionTokenTotals)
async def get_ai_session_token_totals(
    session_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> AiSessionTokenTotals:
    return AiSessionTokenTotals.model_validate(
        await load_ai_session_token_totals(
            user_id=current_user.actor, session_id=session_id
        )
    )


class AiReportingCurrency(_UsageModel):
    currency: str | None = None
    usd_rate: str | None = None
    as_of: date


@router.get("/reporting-currency", response_model=AiReportingCurrency)
async def get_ai_reporting_currency(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> AiReportingCurrency:
    """Display conversion only. Original provider accounting remains in USD."""
    day = ledger_business_date()
    with ledger_owner_scope(current_user.actor):
        ledger = await LedgerRepository(
            owner_user_id=current_user.actor
        ).find_existing_reporting_context()
        if ledger is None:
            return AiReportingCurrency(as_of=day)
        currency = ledger.reporting_currency
        try:
            rate = await LedgerFxService(
                market_data_provider=get_market_data_engine(),
                ledger_id=ledger.ledger_id,
                owner_user_id=current_user.actor,
            ).get_rate("USD", currency, as_of=day)
        except MissingFxRatesError:
            return AiReportingCurrency(currency=currency, as_of=day)
        return AiReportingCurrency(currency=currency, usd_rate=str(rate), as_of=day)


class AiTokenActivityDay(_UsageModel):
    date: str
    count: int = Field(ge=0)


class AiTokenActivityResponse(_UsageModel):
    start_date: str
    end_date: str
    days: list[AiTokenActivityDay]


@router.get("/activity", response_model=AiTokenActivityResponse)
async def get_ai_token_activity(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    start_date: Annotated[date, Query()],
    end_date: Annotated[date, Query()],
) -> AiTokenActivityResponse:
    return AiTokenActivityResponse.model_validate(
        await load_ai_token_activity(
            user_id=current_user.actor,
            start_date=start_date,
            end_date=end_date,
        )
    )
