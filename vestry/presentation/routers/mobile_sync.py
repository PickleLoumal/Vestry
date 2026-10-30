"""Mobile is a consumer of the canonical Ledger, not a second write engine."""

from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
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


@router.post(
    "/pairing-qr",
    response_class=Response,
    responses={
        200: {
            "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}
        }
    },
)
async def pairing_qr(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    """Issue a binding only from the authenticated local desktop interface."""
    import json
    import socket

    from vestry.desktop.mobile_access import (
        access_directory,
        authenticate_device,
        issue_pairing,
        pairing_qr_png,
    )

    desktop_transport = (
        request.client is not None and request.client.host in {"127.0.0.1", "::1"}
    ) or (
        request.client is None
        and getattr(request.state, "desktop_startup_authenticated", False)
    )
    if (
        not settings.is_local_app_runtime
        or not desktop_transport
        or request.headers.get("X-Vestry-User") != "1"
    ):
        raise HTTPException(
            status_code=403, detail="Open Mobile in the Vestry desktop app"
        )
    directory = access_directory()
    ensure_listener = getattr(request.app.state, "ensure_mobile_listener", None)
    if directory is None or ensure_listener is None:
        raise HTTPException(
            status_code=503, detail="Mobile pairing requires the desktop app"
        )
    async with request.app.state.mobile_pairing_lock:
        pairings = request.app.state.mobile_pairings
        pairing = pairings.get(current_user.actor)
        if (
            pairing is None
            or authenticate_device("Bearer " + pairing["access_token"]) is None
        ):
            config_path = directory / "listener.json"
            port = (
                json.loads(config_path.read_text())["port"]
                if config_path.exists()
                else 8643
            )
            hostname = socket.gethostname().removesuffix(".")
            if not hostname.endswith(".local"):
                hostname += ".local"
            pairing = issue_pairing(
                directory,
                actor=current_user.actor,
                name="iPhone",
                url=f"https://{hostname}:{port}",
                port=port,
            )
            pairings[current_user.actor] = pairing
        try:
            await ensure_listener()
        except (OSError, RuntimeError, TimeoutError) as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Mobile connection could not start. "
                    "Check the connection port and try again."
                ),
            ) from exc
        return Response(
            content=pairing_qr_png(pairing),
            media_type="image/png",
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )
