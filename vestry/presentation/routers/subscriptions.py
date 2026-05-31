"""
Subscriptions router.

Recurring app subscriptions with optional automatic posting.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.application.services.app_store import lookup_app_store_metadata
from vestry.application.services.subscription_icons import resolve_subscription_icon
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.presentation.dependencies import get_current_user
from vestry.presentation.schemas.subscriptions import (
    SubscriptionAppStoreLookupResponse,
    SubscriptionAutoPostResponse,
    SubscriptionAutoPostRunRequest,
    SubscriptionCreateRequest,
    SubscriptionDeleteResponse,
    SubscriptionListResponse,
    SubscriptionResponse,
    SubscriptionUpdateRequest,
)

router = APIRouter()


def _repo() -> LedgerSubscriptionRepository:
    return LedgerSubscriptionRepository()


@router.get(
    "",
    response_model=SubscriptionListResponse,
    dependencies=[Depends(get_current_user)],
)
async def list_subscriptions(
    active_only: bool = Query(True),
) -> SubscriptionListResponse:
    repo = _repo()
    rows = await repo.list(active_only=active_only)
    return SubscriptionListResponse(
        items=[SubscriptionResponse.model_validate(row) for row in rows],
        total=len(rows),
    )


@router.post(
    "", response_model=SubscriptionResponse, dependencies=[Depends(get_current_user)]
)
async def create_subscription(
    request: SubscriptionCreateRequest,
) -> SubscriptionResponse:
    repo = _repo()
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
            frequency=request.frequency,
            billing_anchor_date=request.billing_anchor_date,
            category_id=request.category_id,
            account_id=request.account_id,
            tags=request.tags,
            auto_post=request.auto_post,
            active=request.active,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SubscriptionResponse.model_validate(row)


@router.get(
    "/app-store/lookup",
    response_model=SubscriptionAppStoreLookupResponse,
    dependencies=[Depends(get_current_user)],
)
async def lookup_subscription_app_store_url(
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
    dependencies=[Depends(get_current_user)],
)
async def update_subscription(
    request: SubscriptionUpdateRequest,
    subscription_id: str = Path(..., description="Subscription ID"),
) -> SubscriptionResponse:
    repo = _repo()
    changes = request.model_dump(exclude_unset=True)
    if "name" in changes or "source_url" in changes:
        existing = await repo.get_by_id(subscription_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Subscription not found")
        icon_identity = await resolve_subscription_icon(
            changes.get("name") or existing["name"],
            changes.get("source_url", existing.get("source_url")),
        )
        changes.update(
            {
                "icon_source": icon_identity.icon_source,
                "icon_key": icon_identity.icon_key,
                "icon_url": icon_identity.icon_url,
            }
        )
    try:
        row = await repo.update(
            subscription_id,
            **changes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return SubscriptionResponse.model_validate(row)


@router.delete(
    "/{subscription_id}",
    response_model=SubscriptionDeleteResponse,
    dependencies=[Depends(get_current_user)],
)
async def delete_subscription(
    subscription_id: str = Path(..., description="Subscription ID"),
) -> SubscriptionDeleteResponse:
    repo = _repo()
    deleted = await repo.delete(subscription_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return SubscriptionDeleteResponse(success=True, message="Subscription deleted")


@router.post(
    "/auto-post/run",
    response_model=SubscriptionAutoPostResponse,
    dependencies=[Depends(get_current_user)],
)
async def run_subscription_auto_post(
    request: SubscriptionAutoPostRunRequest,
) -> SubscriptionAutoPostResponse:
    repo = _repo()
    result = await repo.run_auto_post(as_of=request.as_of)
    return SubscriptionAutoPostResponse.model_validate(result)
