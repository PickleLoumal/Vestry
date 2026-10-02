"""Authenticated HTTP API for the durable Financial Mission control plane."""

from __future__ import annotations

from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from vestry.config import settings

from vestry.ledger.tenancy import ledger_owner_scope
from vestry.mission.contracts import (
    FinancialMissionConflictError,
    FinancialMissionInvariantError,
    FinancialMissionNotFoundError,
    FinancialMissionStatus,
)
from vestry.mission.service import FinancialMissionService
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import (
    get_financial_mission_service,
)
from vestry.presentation.schemas.financial_missions import (
    FinancialMissionEventResponse,
    FinancialMissionEventsResponse,
    FinancialMissionListResponse,
    FinancialMissionResponse,
)

router = APIRouter(dependencies=[Depends(get_current_user)])


def _require_mission_service(
    service: Annotated[
        FinancialMissionService | None,
        Depends(get_financial_mission_service),
    ],
) -> FinancialMissionService:
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Financial Mission storage is unavailable"
                if settings.financial_missions_enabled
                else "Financial Missions are disabled"
            ),
        )
    return service


def _raise_public_error(exc: Exception) -> NoReturn:
    if isinstance(exc, FinancialMissionNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, FinancialMissionConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, (FinancialMissionInvariantError, ValueError)):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


@router.get(
    "/financial-missions",
    response_model=FinancialMissionListResponse,
)
async def list_financial_missions(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[FinancialMissionService, Depends(_require_mission_service)],
    ledger_id: Annotated[UUID | None, Query()] = None,
    statuses: Annotated[
        list[FinancialMissionStatus] | None,
        Query(alias="status"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(min_length=1)] = None,
) -> FinancialMissionListResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            missions = await service.list_missions(
                user_id=current_user.actor,
                ledger_id=ledger_id,
                statuses=tuple(statuses or ()),
                limit=limit + 1,
                cursor=cursor,
            )
        page = tuple(missions[:limit])
        has_more = len(missions) > limit
        return FinancialMissionListResponse(
            missions=page,
            next_cursor=str(page[-1].id) if has_more else None,
            has_more=has_more,
        )
    except Exception as exc:
        _raise_public_error(exc)


@router.get(
    "/financial-missions/by-session/{session_id}",
    response_model=FinancialMissionResponse | None,
)
async def get_financial_mission_by_session(
    session_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[FinancialMissionService, Depends(_require_mission_service)],
) -> FinancialMissionResponse | None:
    try:
        with ledger_owner_scope(current_user.actor):
            projection = await service.get_mission_by_origin_session(
                user_id=current_user.actor,
                origin_session_id=session_id,
            )
        if projection is None:
            return None
        return FinancialMissionResponse.from_projection(projection)
    except HTTPException:
        raise
    except Exception as exc:
        _raise_public_error(exc)


@router.get(
    "/financial-missions/{mission_id}/events",
    response_model=FinancialMissionEventsResponse,
)
async def get_financial_mission_events(
    mission_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[FinancialMissionService, Depends(_require_mission_service)],
    after_seq: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> FinancialMissionEventsResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            projection = await service.get_mission(
                user_id=current_user.actor,
                mission_id=mission_id,
            )
            if projection is None:
                raise FinancialMissionNotFoundError("Financial Mission not found")
            events = await service.read_events(
                user_id=current_user.actor,
                mission_id=mission_id,
                after_seq=after_seq,
                limit=limit + 1,
            )
        page = tuple(events[:limit])
        return FinancialMissionEventsResponse(
            events=tuple(
                FinancialMissionEventResponse.from_domain(item) for item in page
            ),
            next_after_seq=page[-1].seq if page else after_seq,
            has_more=len(events) > limit,
        )
    except Exception as exc:
        _raise_public_error(exc)


@router.get(
    "/financial-missions/{mission_id}",
    response_model=FinancialMissionResponse,
)
async def get_financial_mission(
    mission_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[FinancialMissionService, Depends(_require_mission_service)],
) -> FinancialMissionResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            projection = await service.get_mission(
                user_id=current_user.actor,
                mission_id=mission_id,
            )
        if projection is None:
            raise HTTPException(status_code=404, detail="Financial Mission not found")
        return FinancialMissionResponse.from_projection(projection)
    except HTTPException:
        raise
    except Exception as exc:
        _raise_public_error(exc)


__all__ = ["router"]
