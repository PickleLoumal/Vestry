"""Mobile is a consumer of the canonical Ledger, not a second write engine."""

from vestry.presentation.dependencies.providers import get_market_data_engine

from fastapi import APIRouter, Depends, HTTPException, Query

from vestry.application.services.mobile_reference import MobileReferenceService
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user

router = APIRouter()


@router.get("/reference")
async def reference_snapshot(
    current_user: CurrentUser = Depends(get_current_user),
    known_revision: int | None = Query(None, ge=0),
    ledger_id: str | None = Query(None),
) -> dict:
    try:
        service = MobileReferenceService(
            actor=current_user.actor, timezone=current_user.timezone, market_data_provider=get_market_data_engine()
        )
        snapshot = await service.snapshot(
            known_revision=known_revision if ledger_id else None
        )
        if ledger_id is not None and snapshot["ledger_id"] != ledger_id:
            raise HTTPException(
                status_code=409,
                detail="Computer ledger differs from this phone binding",
            )
        return snapshot
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
