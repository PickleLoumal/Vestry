"""
Quant router.

Handles direct Quant agent endpoints for financial analysis.

Architecture Note:
- Service Layer (QuantAgent): Returns Pydantic Model objects
- Router Layer (here): Declares response_model, lets FastAPI handle serialization
- Uses Dependency Injection for QuantAgent (singleton via FastAPI Depends)
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from vestry.agents.quant.models import (
    CategoryMatrixResponse,
    QuantFlowSummary,
    QuantReport,
)
from vestry.agents.quant.overview_period import (
    OverviewPeriodRangeError,
    QuantOverviewPeriodReader,
)
from vestry.domain.interfaces import IQuantAgent
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_market_data_engine,
    get_quant_agent,
)
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.schemas.quant import (
    QuantDeepScanRequest,
    QuantFlowSummaryRequest,
    QuantOverviewPeriodResponse,
    QuantPositionResponse,
)

logger = get_logger(__name__)

router = APIRouter()


@router.get(
    "/position",
    response_model=QuantPositionResponse,
    dependencies=[Depends(get_current_user)],
)
async def quant_position(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    as_of: date = Query(
        ...,
        description="Inclusive business date for the balance position",
    ),
) -> QuantPositionResponse:
    """Return stock KPIs at an explicit date boundary for period-aware dashboards."""
    repo = LedgerAnalyticsRepository(
        market_data_provider=get_market_data_engine(),
        owner_user_id=current_user.actor,
    )
    try:
        position = await repo.get_net_worth(as_of=as_of)
        structure = position.get("financial_structure") or {}
        return QuantPositionResponse(
            as_of=as_of,
            net_worth=float(position["net_worth"])
            if position["net_worth"] is not None
            else None,
            liquid_assets=(
                float(structure["liquid_assets"])
                if structure.get("liquid_assets") is not None
                else None
            ),
            reporting_currency=str(position["reporting_currency"]),
        )
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        logger.exception(
            "quant_position_error",
            as_of=as_of.isoformat(),
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch quant position",
        ) from exc


@router.get(
    "/overview-period",
    response_model=QuantOverviewPeriodResponse,
    dependencies=[Depends(get_current_user)],
)
async def quant_overview_period(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    start_date: date = Query(..., description="Inclusive Overview range start"),
    end_date: date = Query(..., description="Inclusive Overview range end"),
) -> QuantOverviewPeriodResponse:
    """Return the canonical position, flow, and comparison read for Overview."""
    reader = QuantOverviewPeriodReader(
        LedgerAnalyticsRepository(
            market_data_provider=get_market_data_engine(),
            owner_user_id=current_user.actor,
        )
    )
    try:
        result = await reader.read(start_date=start_date, end_date=end_date)
    except OverviewPeriodRangeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        logger.exception(
            "quant_overview_period_error",
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch Overview period",
        ) from exc

    payload = asdict(result)
    payload["positions"] = list(payload["positions"])
    payload["flows"] = list(payload["flows"])
    try:
        return QuantOverviewPeriodResponse.model_validate(payload)
    except Exception as exc:
        logger.exception(
            "quant_overview_period_response_error",
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to serialize Overview period",
        ) from exc


@router.post(
    "/flow-summary",
    response_model=QuantFlowSummary,
    dependencies=[Depends(get_current_user)],
)
async def quant_flow_summary(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    body: QuantFlowSummaryRequest = Body(default_factory=QuantFlowSummaryRequest),
) -> QuantFlowSummary:
    """Read the canonical flow facts without constructing a full deep scan."""
    from vestry.agents.quant.flow_summary import QuantFlowSummaryReader

    reader = QuantFlowSummaryReader(
        LedgerAnalyticsRepository(
            market_data_provider=get_market_data_engine(),
            owner_user_id=current_user.actor,
        )
    )
    try:
        with ledger_owner_scope(current_user.actor):
            return await reader.read(cash_flow_months=body.cash_flow_months)
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        logger.exception("quant_flow_summary_error", error=str(exc))
        raise HTTPException(
            status_code=500, detail="Failed to read quant flows"
        ) from exc


@router.post(
    "/deepscan",
    response_model=QuantReport,
    response_model_exclude_none=True,
    dependencies=[Depends(get_current_user)],
)
async def quant_deepscan(
    agent: Annotated[IQuantAgent, Depends(get_quant_agent)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    body: QuantDeepScanRequest = Body(default_factory=QuantDeepScanRequest),
) -> QuantReport:
    """
    Run Quant deep scan analysis directly.

    This endpoint bypasses the full agent pipeline and returns
    raw Quant metrics for faster dashboard rendering.

    Args:
        agent: QuantAgent injected via DI (singleton).
        body: Canonical snapshot parameters.

    Returns:
        QuantReport: Strongly-typed Quant analysis results.

    """
    try:
        with ledger_owner_scope(current_user.actor):
            # Service layer returns Pydantic model
            # FastAPI handles serialization via response_model
            return await agent.perform_deep_scan(
                cash_flow_months=body.cash_flow_months,
                account_id=body.account_id,
                account_activity_days=body.account_activity_days,
                tag=body.tag,
                overview_anchor_date=body.overview_anchor_date,
                overview_range_start=body.overview_range_start,
            )

    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        logger.exception(
            "quant_deep_scan_error",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to run quant deep scan",
        ) from exc


@router.get(
    "/category-matrix",
    response_model=CategoryMatrixResponse,
    dependencies=[Depends(get_current_user)],
)
async def quant_category_matrix(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    months: int = Query(12, ge=1, le=60, description="Number of months to include"),
    tag: str | None = Query(None, description="Optional business tag filter"),
) -> CategoryMatrixResponse:
    """Category x month matrix for the Accounts overview.

    Returns per-category income/expense totals per month (with parent subtree
    rollups), plus aligned ``cash_series`` and ``net_series`` for the summary
    rows. Powers the Mercury-style ledger matrix on the Accounts page.
    """
    repo = LedgerAnalyticsRepository(
        market_data_provider=get_market_data_engine(),
        owner_user_id=current_user.actor,
    )
    try:
        result = await repo.get_category_month_matrix(months=months, tag=tag)
        return CategoryMatrixResponse.model_validate(result)
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        logger.exception(
            "quant_category_matrix_error",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch category matrix",
        ) from exc
