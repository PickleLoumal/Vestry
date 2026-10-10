"""Mobile is a consumer of the canonical Ledger, not a second write engine."""

from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from vestry.application.services.mobile_reference import MobileReferenceService
from vestry.application.services.mobile_transactions import (
    MobileSnapshotChanged,
    MobileTransactionService,
)
from vestry.config import settings
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_market_data_engine

router = APIRouter()


@router.get("/transactions")
async def transaction_snapshot(
    ledger_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    known_revision: int | None = Query(None, ge=0),
    snapshot_revision: int | None = Query(None, ge=0),
    after_id: UUID | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
) -> dict:
    try:
        return await MobileTransactionService(actor=current_user.actor).page(
            ledger_id=ledger_id,
            known_revision=known_revision,
            snapshot_revision=snapshot_revision,
            after_id=after_id,
            limit=limit,
        )
    except MobileSnapshotChanged as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Ledger not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/reference")
async def reference_snapshot(
    current_user: CurrentUser = Depends(get_current_user),
    known_revision: int | None = Query(None, ge=0),
    ledger_id: str | None = Query(None),
) -> dict:
    try:
        service = MobileReferenceService(
            actor=current_user.actor,
            timezone=current_user.timezone,
            market_data_provider=get_market_data_engine(),
        )
        snapshot = await service.snapshot(
            known_revision=known_revision if ledger_id else None
        )
        if ledger_id is not None and snapshot["ledger_id"] != ledger_id:
            raise HTTPException(
                status_code=409,
                detail="Computer ledger differs from this phone binding",
            )
        # Profile edits do not advance the Ledger revision. Include the current
        # authenticated profile even when bookkeeping references are unchanged.
        return {
            **snapshot,
            "profile": {
                "username": current_user.username,
                "display_name": current_user.display_name,
                "avatar_url": current_user.avatar_url,
            },
        }
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get(
    "/avatar",
    response_class=FileResponse,
    responses={
        200: {
            "content": {"image/*": {"schema": {"type": "string", "format": "binary"}}}
        }
    },
)
async def profile_avatar(
    current_user: CurrentUser = Depends(get_current_user),
) -> FileResponse:
    path = urlsplit(current_user.avatar_url or "").path
    if not path.startswith("/uploads/avatars/"):
        raise HTTPException(status_code=404, detail="No local profile avatar")
    # Resolve only the avatar selected by the paired user's canonical profile.
    filename = Path(path).name
    avatar = Path(settings.user_avatar_upload_root) / "avatars" / filename
    if not avatar.is_file():
        raise HTTPException(status_code=404, detail="Profile avatar not found")
    return FileResponse(avatar)
