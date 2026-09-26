"""Goal router — revisioned definitions, lifecycle, health, and funding."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from vestry.application.services.goal_funding_contract import (
    GoalArchiveActionability,
    GoalFundingBindingActionability,
    GoalTransferQuote,
)
from vestry.domain.goals import (
    GoalCommandStateConflictError,
    GoalIdempotencyConflictError,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.logging import get_logger
from vestry.presentation.dependencies import get_current_user
from vestry.presentation.dependencies.providers import get_market_data_engine
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.schemas.goals import (
    GoalArchivePreviewRequest,
    GoalArchiveRequest,
    GoalContributionPreviewRequest,
    GoalContributionRequest,
    GoalCreateRequest,
    GoalDefinitionRevisionRequest,
    GoalFactorCatalogResponse,
    GoalFundingBalanceInclusionRequest,
    GoalFundingBindingPreviewRequest,
    GoalFundingBindRequest,
    GoalFundingHistoryResponse,
    GoalFundingRebindRequest,
    GoalFundingUnbindRequest,
    GoalFundsMutationResponse,
    GoalHealthSeriesBatchResponse,
    GoalLifecycleState,
    GoalLifecycleTransitionRequest,
    GoalMetricSeriesResponse,
    GoalMutationResponse,
    GoalPortfolioResponse,
    GoalReleasePreviewRequest,
    GoalReleaseRequest,
    GoalResponse,
)

logger = get_logger(__name__)

router = APIRouter(dependencies=[Depends(get_current_user)])


def _get_repository():
    from vestry.ledger.repositories.goal import LedgerGoalRepository

    return LedgerGoalRepository(market_data_provider=get_market_data_engine())


def _get_assessment_service():
    from vestry.application.services.goal_assessment import GoalAssessmentService

    return GoalAssessmentService(
        market_data_provider=get_market_data_engine(),
        goal_repository=_get_repository(),
    )


def _get_funding_action_service():
    from vestry.application.services.goal_funding_actions import (
        GoalFundingActionService,
    )

    return GoalFundingActionService(
        market_data_provider=get_market_data_engine(),
        goal_repository=_get_repository(),
    )


def _map_goal(row: dict[str, Any]) -> GoalResponse:
    return GoalResponse.model_validate(row)


def _map_command_goal(row: dict[str, Any]) -> GoalResponse:
    payload = dict(row)
    payload.pop("ledger_id", None)
    payload.pop("_command_receipt", None)
    return GoalResponse.model_validate(payload)


def _mutation_response(
    row: dict[str, Any],
    *,
    message: str,
) -> GoalMutationResponse:
    receipt = row.get("_command_receipt")
    if not isinstance(receipt, dict):
        raise RuntimeError("Goal terminal command returned no command receipt")
    return GoalMutationResponse(
        success=True,
        goal=_map_command_goal(row),
        message=message,
        command_receipt=receipt,
    )


@router.get("/factors/catalog", response_model=GoalFactorCatalogResponse)
async def get_goal_factor_catalog() -> GoalFactorCatalogResponse:
    from vestry.domain.goals import goal_factor_catalog_payload

    return GoalFactorCatalogResponse.model_validate(goal_factor_catalog_payload())


@router.get("/portfolio", response_model=GoalPortfolioResponse)
async def get_goal_portfolio(
    lifecycle_states: Annotated[
        tuple[GoalLifecycleState, ...] | None,
        Query(
            description=(
                "Lifecycle states to include. When omitted, the portfolio includes "
                "active and paused monitoring Goals."
            )
        ),
    ] = None,
) -> GoalPortfolioResponse:
    try:
        service = _get_assessment_service()
        selected_states = (
            (GoalLifecycleState.ACTIVE, GoalLifecycleState.PAUSED)
            if lifecycle_states is None
            else lifecycle_states
        )
        result = await service.portfolio(
            lifecycle_states=tuple(state.value for state in selected_states)
        )
        return GoalPortfolioResponse.model_validate(result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_portfolio_error", error=str(exc))
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch Goal portfolio",
        ) from exc


@router.get("/health-series", response_model=GoalHealthSeriesBatchResponse)
async def get_goal_health_series_batch(
    goal_ids: Annotated[list[str], Query()],
    factor_keys: Annotated[list[str] | None, Query()] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    include_partial: Annotated[bool, Query()] = True,
) -> GoalHealthSeriesBatchResponse:
    resolved_end = end_date or ledger_business_date()
    resolved_start = start_date or (resolved_end - timedelta(days=365))
    try:
        result = await _get_assessment_service().health_series_batch(
            goal_ids,
            factor_keys=factor_keys,
            start_date=resolved_start,
            end_date=resolved_end,
            include_partial=include_partial,
        )
        return GoalHealthSeriesBatchResponse.model_validate(result)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Goal not found: {exc.args[0]}",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_health_series_batch_error", error=str(exc))
        raise HTTPException(
            status_code=500,
            detail="Failed to read Goal health series",
        ) from exc


@router.get("/{goal_id}/metric-series", response_model=GoalMetricSeriesResponse)
async def get_goal_metric_series(
    goal_id: str,
    factor_rule_ids: Annotated[list[str] | None, Query()] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    include_partial: Annotated[bool, Query()] = True,
) -> GoalMetricSeriesResponse:
    resolved_end = end_date or ledger_business_date()
    resolved_start = start_date or (resolved_end - timedelta(days=365))
    try:
        result = await _get_assessment_service().metric_series(
            goal_id,
            factor_rule_ids=factor_rule_ids,
            start_date=resolved_start,
            end_date=resolved_end,
            include_partial=include_partial,
        )
        return GoalMetricSeriesResponse.model_validate(result)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Goal not found: {exc.args[0]}",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_metric_series_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(
            status_code=500,
            detail="Failed to read Goal metric series",
        ) from exc


@router.get("/{goal_id}", response_model=GoalResponse)
async def get_goal(goal_id: str) -> GoalResponse:
    try:
        row = await _get_assessment_service().definition(goal_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _map_goal(row)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_get_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to fetch goal") from exc


@router.get(
    "/{goal_id}/funding-history",
    response_model=GoalFundingHistoryResponse,
)
async def get_goal_funding_history(goal_id: str) -> GoalFundingHistoryResponse:
    try:
        row = await _get_repository().funding_history(goal_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return GoalFundingHistoryResponse.model_validate(row)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "goal_funding_history_error",
            error=str(exc),
            goal_id=goal_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to read Goal funding history",
        ) from exc


@router.post("", response_model=GoalMutationResponse)
async def create_goal(request: GoalCreateRequest) -> GoalMutationResponse:
    repo = _get_repository()
    try:
        row = await repo.create(request.model_dump(mode="json"))
        return _mutation_response(
            row,
            message="Goal created successfully",
        )
    except (GoalCommandStateConflictError, GoalIdempotencyConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_create_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to create goal") from exc


@router.post("/{goal_id}/funding-bindings", response_model=GoalMutationResponse)
async def bind_goal_funding(
    goal_id: str,
    request: GoalFundingBindRequest,
) -> GoalMutationResponse:
    try:
        row = await _get_repository().bind_funding(
            goal_id,
            request.model_dump(mode="json"),
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _mutation_response(
            row,
            message="Goal funding bound successfully",
        )
    except HTTPException:
        raise
    except (GoalCommandStateConflictError, GoalIdempotencyConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_funding_bind_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(
            status_code=500,
            detail="Failed to bind Goal funding",
        ) from exc


@router.post(
    "/{goal_id}/funding-bindings/preview",
    response_model=GoalFundingBindingActionability,
)
async def preview_goal_funding_binding(
    goal_id: str,
    request: GoalFundingBindingPreviewRequest,
) -> GoalFundingBindingActionability:
    try:
        result = await _get_funding_action_service().preview_binding(
            goal_id=goal_id,
            action=request.action,
            funding_mode=(
                request.funding_mode.value if request.funding_mode is not None else None
            ),
            existing_account_id=request.existing_account_id,
            include_account_balance=request.include_account_balance,
            funds_disposition=request.funds_disposition,
        )
        return result
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "goal_funding_binding_preview_error",
            error=str(exc),
            goal_id=goal_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to preview Goal funding binding",
        ) from exc


@router.post(
    "/{goal_id}/funding-bindings/rebind",
    response_model=GoalMutationResponse,
)
async def rebind_goal_funding(
    goal_id: str,
    request: GoalFundingRebindRequest,
) -> GoalMutationResponse:
    try:
        row = await _get_repository().rebind_funding(
            goal_id,
            request.model_dump(mode="json"),
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _mutation_response(
            row,
            message="Goal funding rebound successfully",
        )
    except HTTPException:
        raise
    except (GoalCommandStateConflictError, GoalIdempotencyConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "goal_funding_rebind_error",
            error=str(exc),
            goal_id=goal_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to rebind Goal funding",
        ) from exc


@router.post(
    "/{goal_id}/funding-bindings/balance-inclusion",
    response_model=GoalMutationResponse,
)
async def set_goal_funding_balance_inclusion(
    goal_id: str,
    request: GoalFundingBalanceInclusionRequest,
) -> GoalMutationResponse:
    try:
        row = await _get_repository().set_funding_balance_inclusion(
            goal_id,
            request.model_dump(mode="json"),
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _mutation_response(
            row,
            message="Goal balance inclusion updated successfully",
        )
    except HTTPException:
        raise
    except (GoalCommandStateConflictError, GoalIdempotencyConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "goal_funding_balance_inclusion_error",
            error=str(exc),
            goal_id=goal_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to update Goal balance inclusion",
        ) from exc


@router.post(
    "/{goal_id}/funding-bindings/unbind",
    response_model=GoalMutationResponse,
)
async def unbind_goal_funding(
    goal_id: str,
    request: GoalFundingUnbindRequest,
) -> GoalMutationResponse:
    try:
        row = await _get_repository().unbind_funding(
            goal_id,
            reason=request.reason,
            idempotency_key=request.idempotency_key,
            expected_state=request.expected_state.model_dump(mode="json"),
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _mutation_response(
            row,
            message="Goal funding unbound successfully",
        )
    except HTTPException:
        raise
    except (GoalCommandStateConflictError, GoalIdempotencyConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "goal_funding_unbind_error",
            error=str(exc),
            goal_id=goal_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to unbind Goal funding",
        ) from exc


@router.post(
    "/{goal_id}/contributions/preview",
    response_model=GoalTransferQuote,
)
async def preview_goal_contribution(
    goal_id: str,
    request: GoalContributionPreviewRequest,
) -> GoalTransferQuote:
    try:
        quote = await _get_funding_action_service().quote_transfer(
            goal_id=goal_id,
            direction="contribution",
            counterparty_account_id=request.source_account_id,
            amount=request.amount,
            settled_amount=request.settled_amount,
            executed_fx_rate=request.executed_fx_rate,
            fx_fee_amount=request.fx_fee_amount,
            fx_fee_currency=request.fx_fee_currency,
        )
        return quote
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "goal_contribution_preview_error",
            error=str(exc),
            goal_id=goal_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to preview Goal contribution",
        ) from exc


@router.post(
    "/{goal_id}/contributions",
    response_model=GoalFundsMutationResponse,
)
async def contribute_to_goal(
    goal_id: str,
    request: GoalContributionRequest,
) -> GoalFundsMutationResponse:
    try:
        command = request.write_payload
        if command.goal_id != goal_id:
            raise HTTPException(
                status_code=400,
                detail="Goal write payload does not match the route Goal",
            )
        result = await _get_funding_action_service().execute_transfer(
            command,
            idempotency_key=request.idempotency_key,
        )
        return GoalFundsMutationResponse(
            success=True,
            goal=_map_command_goal(dict(result["goal"])),
            transaction=dict(result["transaction"]),
            message="Contribution posted successfully",
        )
    except HTTPException:
        raise
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    except GoalCommandStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_contribution_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to fund goal") from exc


@router.post(
    "/{goal_id}/releases/preview",
    response_model=GoalTransferQuote,
)
async def preview_goal_release(
    goal_id: str,
    request: GoalReleasePreviewRequest,
) -> GoalTransferQuote:
    try:
        quote = await _get_funding_action_service().quote_transfer(
            goal_id=goal_id,
            direction="release",
            counterparty_account_id=request.destination_account_id,
            amount=request.amount,
            settled_amount=request.settled_amount,
            executed_fx_rate=request.executed_fx_rate,
            fx_fee_amount=request.fx_fee_amount,
            fx_fee_currency=request.fx_fee_currency,
        )
        return quote
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "goal_release_preview_error",
            error=str(exc),
            goal_id=goal_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to preview Goal release",
        ) from exc


@router.post(
    "/{goal_id}/releases",
    response_model=GoalFundsMutationResponse,
)
async def release_from_goal(
    goal_id: str,
    request: GoalReleaseRequest,
) -> GoalFundsMutationResponse:
    try:
        command = request.write_payload
        if command.goal_id != goal_id:
            raise HTTPException(
                status_code=400,
                detail="Goal write payload does not match the route Goal",
            )
        result = await _get_funding_action_service().execute_transfer(
            command,
            idempotency_key=request.idempotency_key,
        )
        return GoalFundsMutationResponse(
            success=True,
            goal=_map_command_goal(dict(result["goal"])),
            transaction=dict(result["transaction"]),
            message="Funds released successfully",
        )
    except HTTPException:
        raise
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    except GoalCommandStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_release_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(
            status_code=500, detail="Failed to release goal funds"
        ) from exc


@router.post(
    "/{goal_id}/archive/preview",
    response_model=GoalArchiveActionability,
)
async def preview_funded_goal_archive(
    goal_id: str,
    request: GoalArchivePreviewRequest = Body(
        default_factory=GoalArchivePreviewRequest
    ),
) -> GoalArchiveActionability:
    try:
        actionability = await _get_funding_action_service().preview_archive(
            goal_id=goal_id,
            replacement_account_ids=request.replacement_account_ids,
            fx_overrides=request.fx_overrides,
        )
        return actionability
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_archive_preview_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(
            status_code=500,
            detail="Failed to preview Goal archive",
        ) from exc


@router.post("/{goal_id}/archive", response_model=GoalMutationResponse)
async def archive_funded_goal(
    goal_id: str,
    request: GoalArchiveRequest,
) -> GoalMutationResponse:
    try:
        command = request.write_payload
        if command.goal_id != goal_id:
            raise HTTPException(
                status_code=400,
                detail="Goal write payload does not match the route Goal",
            )
        row = await _get_funding_action_service().execute_archive(
            command,
            idempotency_key=request.idempotency_key,
        )
        return _mutation_response(
            row,
            message="Funded Goal archived successfully",
        )
    except HTTPException:
        raise
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Goal not found") from exc
    except (GoalCommandStateConflictError, GoalIdempotencyConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_archive_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to archive goal") from exc


@router.post("/{goal_id}/definition-revisions", response_model=GoalMutationResponse)
async def create_goal_definition_revision(
    goal_id: str,
    request: GoalDefinitionRevisionRequest,
) -> GoalMutationResponse:
    repo = _get_repository()
    try:
        row = await repo.create_definition_revision(
            goal_id,
            request.definition.model_dump(mode="json"),
            idempotency_key=request.idempotency_key,
            expected_state=request.expected_state.model_dump(mode="json"),
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _mutation_response(
            row,
            message="Goal definition revised successfully",
        )
    except HTTPException:
        raise
    except (GoalCommandStateConflictError, GoalIdempotencyConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_revision_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to revise Goal") from exc


@router.post("/{goal_id}/lifecycle-transitions", response_model=GoalMutationResponse)
async def transition_goal_lifecycle(
    goal_id: str,
    request: GoalLifecycleTransitionRequest,
) -> GoalMutationResponse:
    try:
        row = await _get_repository().transition_lifecycle(
            goal_id,
            to_state=request.to_state.value,
            reason=request.reason,
            idempotency_key=request.idempotency_key,
            expected_state=request.expected_state.model_dump(mode="json"),
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _mutation_response(
            row,
            message="Goal lifecycle transitioned successfully",
        )
    except HTTPException:
        raise
    except (GoalCommandStateConflictError, GoalIdempotencyConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_lifecycle_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(
            status_code=500, detail="Failed to transition Goal lifecycle"
        ) from exc
