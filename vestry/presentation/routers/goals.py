"""Goal router — quantified financial guardrails and planning targets."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    normalize_currency_code,
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_quant_agent,
)
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.schemas.goals import (
    GoalArchivePreviewRequest,
    GoalArchivePreviewResponse,
    GoalArchiveRequest,
    GoalArchiveReturnLegResponse,
    GoalContributionPreviewRequest,
    GoalContributionRequest,
    GoalCreateRequest,
    GoalEvaluationResponse,
    GoalFundsDirection,
    GoalFundsMutationResponse,
    GoalFundsPreviewResponse,
    GoalListResponse,
    GoalMutationResponse,
    GoalReleasePreviewRequest,
    GoalReleaseRequest,
    GoalResponse,
    GoalUpdateRequest,
)
from vestry.presentation.schemas.quant import QuantDeepScanRequest

logger = get_logger(__name__)

router = APIRouter(dependencies=[Depends(get_current_user)])


def _get_repository():
    from vestry.ledger.repositories.goal import LedgerGoalRepository

    return LedgerGoalRepository()


def _get_evaluation_service():
    from vestry.application.services.goal_evaluation import GoalEvaluationService

    return GoalEvaluationService(repository=_get_repository())


def _get_account_repository():
    from vestry.ledger.repositories.account import LedgerAccountRepository

    return LedgerAccountRepository()


def _get_fx_service():
    from vestry.ledger.repositories.fx import LedgerFxService

    return LedgerFxService()


def _map_goal(row: dict[str, Any]) -> GoalResponse:
    return GoalResponse.model_validate(row)


def _actor_from_current_user(current_user: CurrentUser | dict[str, Any]) -> str | None:
    if isinstance(current_user, dict):
        actor = current_user.get("actor")
        return str(actor) if actor else None
    actor = getattr(current_user, "actor", None)
    return str(actor) if actor else None


async def _preview_goal_funds_transfer(
    *,
    goal_id: str,
    direction: GoalFundsDirection,
    counterparty_account_id: str,
    amount: float,
) -> GoalFundsPreviewResponse:
    goal = await _get_repository().get_by_id(goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found")

    savings = goal.get("savings")
    if not isinstance(savings, dict):
        raise ValueError("Goal is not a savings goal")
    if str(goal.get("status") or "") == "archived":
        raise ValueError("Goal is not an active savings goal")

    funding_account = savings.get("funding_account")
    if not isinstance(funding_account, dict):
        raise ValueError("Goal funding account not found")

    counterparty = await _get_account_repository().get_account_by_id(
        counterparty_account_id
    )
    if (
        counterparty is None
        or str(counterparty.get("type") or "") != "asset"
        or bool(counterparty.get("is_system"))
    ):
        role = (
            "source" if direction == GoalFundsDirection.CONTRIBUTION else "destination"
        )
        raise ValueError(f"{role.capitalize()} must be a real asset account")

    funding_id = str(funding_account.get("id") or "")
    if not funding_id:
        raise ValueError("Goal funding account not found")
    if funding_id == str(counterparty.get("id") or counterparty_account_id):
        raise ValueError("Transfer source and destination must be different accounts")

    funding_currency = normalize_currency_code(
        str(funding_account.get("currency_code") or "")
    )
    counterparty_currency = normalize_currency_code(
        str(counterparty.get("currency_code") or counterparty.get("currency") or "")
    )
    if direction == GoalFundsDirection.CONTRIBUTION:
        source_id = str(counterparty.get("id") or counterparty_account_id)
        source_name = str(counterparty.get("name") or "Account")
        source_currency = counterparty_currency
        destination_id = funding_id
        destination_name = str(funding_account.get("name") or "Goal account")
        destination_currency = funding_currency
    else:
        source_id = funding_id
        source_name = str(funding_account.get("name") or "Goal account")
        source_currency = funding_currency
        destination_id = str(counterparty.get("id") or counterparty_account_id)
        destination_name = str(counterparty.get("name") or "Account")
        destination_currency = counterparty_currency

    source_amount = validate_currency_amount_precision(
        Decimal(str(amount)),
        source_currency,
    )
    available_balance = Decimal(
        str(
            counterparty.get("current_balance", 0)
            if direction == GoalFundsDirection.CONTRIBUTION
            else funding_account.get("current_balance", 0)
        )
    )
    if source_amount > available_balance:
        if direction == GoalFundsDirection.CONTRIBUTION:
            raise ValueError("Contribution exceeds the source account balance")
        raise ValueError("Release exceeds the Goal account balance")
    is_cross_currency = source_currency != destination_currency
    if is_cross_currency:
        system_rate = await _get_fx_service().get_rate(
            source_currency,
            destination_currency,
            as_of=ledger_business_date(),
        )
        rate_source = "ledger_fx"
    else:
        system_rate = Decimal("1")
        rate_source = "identity"
    estimated_settlement = quantize_currency_amount(
        source_amount * system_rate,
        destination_currency,
    )

    return GoalFundsPreviewResponse(
        direction=direction,
        source_account_id=source_id,
        source_account_name=source_name,
        source_currency=source_currency,
        destination_account_id=destination_id,
        destination_account_name=destination_name,
        destination_currency=destination_currency,
        source_amount=float(source_amount),
        system_fx_rate=float(system_rate),
        estimated_settled_amount=float(estimated_settlement),
        is_cross_currency=is_cross_currency,
        requires_settlement_confirmation=is_cross_currency,
        rate_source=rate_source,
    )


async def _preview_goal_archive(
    *,
    goal_id: str,
    replacement_account_ids: dict[str, str],
) -> GoalArchivePreviewResponse:
    goal = await _get_repository().get_by_id(goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    savings = goal.get("savings")
    if not isinstance(savings, dict):
        raise ValueError("Goal is not a savings goal")
    if str(goal.get("status") or "") == "archived":
        raise ValueError("Goal is already archived")

    funding_mode = str(savings.get("funding_mode") or "")
    funding_account = savings.get("funding_account")
    if not isinstance(funding_account, dict):
        raise ValueError("Goal funding account not found")
    currency = normalize_currency_code(
        str(funding_account.get("currency_code") or "")
    )
    current = Decimal(str(savings.get("current_amount") or 0))
    if funding_mode == "existing":
        return GoalArchivePreviewResponse(
            funding_mode="existing",
            current_amount=float(current),
            currency=currency,
            can_archive=True,
            return_legs=[],
            blockers=[],
        )
    if funding_mode != "virtual":
        raise ValueError("Savings Goal funding mode is invalid")

    blockers: list[str] = []
    return_legs: list[GoalArchiveReturnLegResponse] = []
    sources = savings.get("source_breakdown")
    if not isinstance(sources, list):
        sources = []
    attributed = sum(
        (
            Decimal(str(source.get("outstanding_amount") or 0))
            for source in sources
            if isinstance(source, dict)
        ),
        start=Decimal("0"),
    )
    if current != attributed:
        blockers.append(
            "Goal balance does not match its funding sources; reconcile it before archiving."
        )

    account_repo = _get_account_repository()
    for raw_source in sources:
        if not isinstance(raw_source, dict):
            continue
        source_id = str(raw_source.get("source_id") or "")
        original_account_id = (
            str(raw_source.get("account_id"))
            if raw_source.get("account_id") is not None
            else None
        )
        original_name = str(raw_source.get("account_name") or "Funding source")
        requested_destination_id = (
            replacement_account_ids.get(source_id)
            or (
                replacement_account_ids.get(original_account_id)
                if original_account_id
                else None
            )
            or original_account_id
        )
        destination = (
            await account_repo.get_account_by_id(requested_destination_id)
            if requested_destination_id
            else None
        )
        destination_is_real_asset = bool(
            destination is not None
            and str(destination.get("type") or "") == "asset"
            and not bool(destination.get("is_system"))
        )
        amount = Decimal(str(raw_source.get("outstanding_amount") or 0))
        if not destination_is_real_asset:
            blockers.append(f"Choose a replacement account for {original_name}.")
            return_legs.append(
                GoalArchiveReturnLegResponse(
                    source_id=source_id,
                    original_account_id=original_account_id,
                    original_account_name=original_name,
                    source_amount=float(amount),
                    source_currency=currency,
                    requires_replacement=True,
                )
            )
            continue

        destination_id = str(
            destination.get("id") or requested_destination_id or ""
        )
        destination_currency = normalize_currency_code(
            str(destination.get("currency_code") or destination.get("currency") or "")
        )
        is_cross_currency = currency != destination_currency
        system_rate = (
            await _get_fx_service().get_rate(
                currency,
                destination_currency,
                as_of=ledger_business_date(),
            )
            if is_cross_currency
            else Decimal("1")
        )
        estimated = quantize_currency_amount(
            amount * system_rate,
            destination_currency,
        )
        return_legs.append(
            GoalArchiveReturnLegResponse(
                source_id=source_id,
                original_account_id=original_account_id,
                original_account_name=original_name,
                destination_account_id=destination_id,
                destination_account_name=str(destination.get("name") or "Account"),
                source_amount=float(amount),
                source_currency=currency,
                destination_currency=destination_currency,
                system_fx_rate=float(system_rate),
                estimated_settled_amount=float(estimated),
                is_cross_currency=is_cross_currency,
                requires_replacement=False,
            )
        )

    return GoalArchivePreviewResponse(
        funding_mode="virtual",
        current_amount=float(current),
        currency=currency,
        can_archive=not blockers,
        return_legs=return_legs,
        blockers=blockers,
    )


@router.get("", response_model=GoalListResponse)
async def list_goals(
    active_only: Annotated[
        bool,
        Query(description="When true, return only active goals for chat guardrails."),
    ] = False,
) -> GoalListResponse:
    repo = _get_repository()
    try:
        rows = await repo.list(active_only=active_only)
        goals = [_map_goal(row) for row in rows]
        return GoalListResponse(goals=goals, total=len(goals))
    except Exception as exc:
        logger.exception("goals_list_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to fetch goals") from exc


@router.get("/{goal_id}", response_model=GoalResponse)
async def get_goal(goal_id: str) -> GoalResponse:
    repo = _get_repository()
    try:
        row = await repo.get_by_id(goal_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return _map_goal(row)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("goal_get_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to fetch goal") from exc


@router.post("", response_model=GoalMutationResponse)
async def create_goal(request: GoalCreateRequest) -> GoalMutationResponse:
    repo = _get_repository()
    try:
        row = await repo.create(request.model_dump(mode="json"))
        return GoalMutationResponse(
            success=True,
            goal=_map_goal(row),
            message="Goal created successfully",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_create_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to create goal") from exc


@router.post(
    "/{goal_id}/contributions/preview",
    response_model=GoalFundsPreviewResponse,
)
async def preview_goal_contribution(
    goal_id: str,
    request: GoalContributionPreviewRequest,
) -> GoalFundsPreviewResponse:
    try:
        return await _preview_goal_funds_transfer(
            goal_id=goal_id,
            direction=GoalFundsDirection.CONTRIBUTION,
            counterparty_account_id=request.source_account_id,
            amount=request.amount,
        )
    except HTTPException:
        raise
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
        result = await _get_repository().contribute(
            goal_id,
            request.model_dump(mode="json", exclude_none=True),
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return GoalFundsMutationResponse(
            success=True,
            goal=_map_goal(result["goal"]),
            transaction=dict(result["transaction"]),
            message="Contribution posted successfully",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_contribution_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to fund goal") from exc


@router.post(
    "/{goal_id}/releases/preview",
    response_model=GoalFundsPreviewResponse,
)
async def preview_goal_release(
    goal_id: str,
    request: GoalReleasePreviewRequest,
) -> GoalFundsPreviewResponse:
    try:
        return await _preview_goal_funds_transfer(
            goal_id=goal_id,
            direction=GoalFundsDirection.RELEASE,
            counterparty_account_id=request.destination_account_id,
            amount=request.amount,
        )
    except HTTPException:
        raise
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
        result = await _get_repository().release(
            goal_id,
            request.model_dump(mode="json", exclude_none=True),
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return GoalFundsMutationResponse(
            success=True,
            goal=_map_goal(result["goal"]),
            transaction=dict(result["transaction"]),
            message="Funds released successfully",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_release_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(
            status_code=500, detail="Failed to release goal funds"
        ) from exc


@router.post(
    "/{goal_id}/archive/preview",
    response_model=GoalArchivePreviewResponse,
)
async def preview_savings_goal_archive(
    goal_id: str,
    request: GoalArchivePreviewRequest = Body(
        default_factory=GoalArchivePreviewRequest
    ),
) -> GoalArchivePreviewResponse:
    try:
        return await _preview_goal_archive(
            goal_id=goal_id,
            replacement_account_ids=request.replacement_account_ids,
        )
    except HTTPException:
        raise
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
async def archive_savings_goal(
    goal_id: str,
    request: GoalArchiveRequest = Body(default_factory=GoalArchiveRequest),
) -> GoalMutationResponse:
    try:
        row = await _get_repository().archive_savings_goal(
            goal_id,
            request.model_dump(mode="json"),
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return GoalMutationResponse(
            success=True,
            goal=_map_goal(row),
            message="Savings goal archived successfully",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_archive_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to archive goal") from exc


@router.post("/evaluate", response_model=GoalEvaluationResponse)
async def evaluate_goals(
    agent: Annotated[Any, Depends(get_quant_agent)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    body: QuantDeepScanRequest = Body(default_factory=QuantDeepScanRequest),
) -> GoalEvaluationResponse:
    try:
        actor = _actor_from_current_user(current_user)
        with ledger_owner_scope(actor):
            quant_report = await agent.perform_deep_scan(
                cash_flow_months=body.cash_flow_months,
                shock_income_drop_pct=body.shock_income_drop_pct,
                shock_expense_increase_pct=body.shock_expense_increase_pct,
                fx_rates=body.fx_rates,
                account_id=body.account_id,
                account_activity_days=body.account_activity_days,
                tag=body.tag,
                overview_anchor_date=body.overview_anchor_date,
                overview_range_start=body.overview_range_start,
            )
        snapshots = await _get_evaluation_service().evaluate_active_goals(quant_report)
        return GoalEvaluationResponse.model_validate(
            {"snapshots": snapshots, "total": len(snapshots)}
        )
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        logger.exception("goals_evaluate_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to evaluate goals") from exc


@router.patch("/{goal_id}", response_model=GoalMutationResponse)
async def update_goal(
    goal_id: str,
    request: GoalUpdateRequest,
) -> GoalMutationResponse:
    repo = _get_repository()
    try:
        row = await repo.update(goal_id, request.to_patch())
        if row is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        return GoalMutationResponse(
            success=True,
            goal=_map_goal(row),
            message="Goal updated successfully",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("goal_update_error", error=str(exc), goal_id=goal_id)
        raise HTTPException(status_code=500, detail="Failed to update goal") from exc
