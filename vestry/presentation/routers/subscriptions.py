"""
Subscriptions router.

Recurring app subscriptions with optional automatic posting.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.application.services.app_store import lookup_app_store_metadata
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.subscription_icons import resolve_subscription_icon
from vestry.ledger.repositories.subscription import StaleSubscriptionVersionError
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.ledger import SubscriptionRepositoryDep
from vestry.presentation.schemas.ledger_reads import LedgerSubscriptionsReadResponse
from vestry.presentation.schemas.subscriptions import (
    SubscriptionAppStoreLookupResponse,
    SubscriptionAutoPostResponse,
    SubscriptionAutoPostRunRequest,
    SubscriptionCreateRequest,
    SubscriptionDeleteResponse,
    SubscriptionListResponse,
    SubscriptionOccurrenceListResponse,
    SubscriptionOccurrenceResponse,
    SubscriptionPauseRequest,
    SubscriptionResponse,
    SubscriptionUpdateRequest,
)

router = APIRouter()


@router.get(
    "",
    response_model=SubscriptionListResponse,
)
async def list_subscriptions(
    repo: SubscriptionRepositoryDep,
    as_of: date = Query(...),
    active_only: bool = Query(True),
) -> SubscriptionListResponse:
    rows = await repo.list(as_of=as_of, active_only=active_only)
    return SubscriptionListResponse(
        items=[SubscriptionResponse.model_validate(row) for row in rows],
        total=len(rows),
        as_of=as_of.isoformat(),
    )


@router.get("/occurrences", response_model=SubscriptionOccurrenceListResponse)
async def list_subscription_occurrences(
    repo: SubscriptionRepositoryDep,
    start_date: date = Query(...),
    end_date: date = Query(...),
    as_of: date = Query(...),
    active_only: bool = Query(False),
) -> SubscriptionOccurrenceListResponse:
    if end_date < start_date:
        raise HTTPException(
            status_code=400, detail="end_date must be on or after start_date"
        )
    rows = await repo.list_occurrences(
        start=start_date,
        end=end_date,
        as_of=as_of,
        active_only=active_only,
    )
    return SubscriptionOccurrenceListResponse(
        items=[SubscriptionOccurrenceResponse.model_validate(row) for row in rows],
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
        as_of=as_of.isoformat(),
    )


@router.get(
    "/read-summary",
    response_model=LedgerSubscriptionsReadResponse,
)
async def read_subscriptions_summary(
    _current_user: CurrentUser = Depends(get_current_user),
    active_only: bool = Query(True),
    as_of: date = Query(...),
) -> LedgerSubscriptionsReadResponse:
    payload = await LedgerReadService().subscriptions_summary(
        active_only=active_only,
        as_of=as_of,
    )
    return LedgerSubscriptionsReadResponse.model_validate(payload)


@router.post("", response_model=SubscriptionResponse)
async def create_subscription(
    request: SubscriptionCreateRequest,
    repo: SubscriptionRepositoryDep,
) -> SubscriptionResponse:
    icon_identity = await resolve_subscription_icon(request.name, request.source_url)
    try:
        row = await repo.create(
            name=request.name,
            source_url=request.source_url,
            icon_source=icon_identity.icon_source,
            icon_key=icon_identity.icon_key,
            icon_url=icon_identity.icon_url,
            amount=request.amount,
            currency=request.currency,
            schedule=request.schedule.model_dump(mode="python"),
            category_id=request.category_id,
            account_id=request.account_id,
            as_of=request.as_of,
            tags=request.tags,
            auto_post=request.auto_post,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SubscriptionResponse.model_validate(row)


@router.get(
    "/app-store/lookup",
    response_model=SubscriptionAppStoreLookupResponse,
)
async def lookup_subscription_app_store_url(
    _current_user: CurrentUser = Depends(get_current_user),
    url: str = Query(..., min_length=1, max_length=2000),
    country: str = Query("us", min_length=2, max_length=2),
) -> SubscriptionAppStoreLookupResponse:
    try:
        metadata = await lookup_app_store_metadata(url, country=country.lower())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="App Store lookup failed") from exc

    return SubscriptionAppStoreLookupResponse(
        app_id=metadata.app_id,
        name=metadata.name,
        artwork_url=metadata.artwork_url,
        bundle_id=metadata.bundle_id,
        source_url=metadata.source_url or url,
    )


@router.patch(
    "/{subscription_id}",
    response_model=SubscriptionResponse,
)
async def update_subscription(
    request: SubscriptionUpdateRequest,
    repo: SubscriptionRepositoryDep,
    subscription_id: str = Path(..., description="Subscription ID"),
) -> SubscriptionResponse:
    patch = request.patch.model_dump(exclude_unset=True) if request.patch else {}
    schedule_change = (
        request.schedule_change.model_dump(mode="python")
        if request.schedule_change is not None
        else None
    )
    if "name" in patch or "source_url" in patch:
        existing = await repo.get_by_id(
            subscription_id,
            as_of=request.as_of,
        )
        if existing is None:
            raise HTTPException(status_code=404, detail="Subscription not found")
        icon_identity = await resolve_subscription_icon(
            patch.get("name") or existing["name"],
            patch.get("source_url", existing.get("source_url")),
        )
        patch.update(
            {
                "icon_source": icon_identity.icon_source,
                "icon_key": icon_identity.icon_key,
                "icon_url": icon_identity.icon_url,
            }
        )
    try:
        row = await repo.update(
            subscription_id,
            expected_version=request.expected_version,
            as_of=request.as_of,
            patch=patch,
            schedule_change=schedule_change,
        )
    except StaleSubscriptionVersionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return SubscriptionResponse.model_validate(row)


@router.post("/{subscription_id}/pause", response_model=SubscriptionResponse)
async def pause_subscription(
    request: SubscriptionPauseRequest,
    repo: SubscriptionRepositoryDep,
    subscription_id: str = Path(...),
) -> SubscriptionResponse:
    try:
        row = await repo.pause(
            subscription_id,
            expected_version=request.expected_version,
            as_of=request.effective_on,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return SubscriptionResponse.model_validate(row)


@router.post("/{subscription_id}/resume", response_model=SubscriptionResponse)
async def resume_subscription(
    request: SubscriptionPauseRequest,
    repo: SubscriptionRepositoryDep,
    subscription_id: str = Path(...),
) -> SubscriptionResponse:
    try:
        row = await repo.resume(
            subscription_id,
            expected_version=request.expected_version,
            as_of=request.effective_on,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return SubscriptionResponse.model_validate(row)


@router.delete(
    "/{subscription_id}",
    response_model=SubscriptionDeleteResponse,
)
async def delete_subscription(
    repo: SubscriptionRepositoryDep,
    subscription_id: str = Path(..., description="Subscription ID"),
    expected_version: int = Query(..., ge=1),
) -> SubscriptionDeleteResponse:
    try:
        deleted = await repo.delete(
            subscription_id,
            expected_version=expected_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return SubscriptionDeleteResponse(success=True, message="Subscription deleted")


@router.post(
    "/auto-post/run",
    response_model=SubscriptionAutoPostResponse,
)
async def run_subscription_auto_post(
    request: SubscriptionAutoPostRunRequest,
    repo: SubscriptionRepositoryDep,
) -> SubscriptionAutoPostResponse:
    result = await repo.run_auto_post(as_of=request.as_of)
    return SubscriptionAutoPostResponse.model_validate(result)
