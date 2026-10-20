"""Authenticated application projection updates over one WebSocket."""

import asyncio
from contextlib import suppress

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from vestry.logging import get_logger
from vestry.presentation.dependencies.providers import get_app_update_bus
from vestry.presentation.websocket_auth import (
    accepted_ws_subprotocol,
    authorize_ws,
    has_bearer_subprotocol,
    ws_origin_allowed,
)
from vestry.runtime.app_updates import (
    AppUpdatesHeartbeat,
    AppUpdatesReady,
    AppUpdatesSubscribe,
    AppUpdateTransportError,
    BackgroundWorkActivity,
)

router = APIRouter()
logger = get_logger(__name__)


@router.websocket("/updates/ws")
async def app_updates_ws(websocket: WebSocket) -> None:
    """Push user-scoped projection invalidations after canonical state commits."""

    if has_bearer_subprotocol(websocket):
        await websocket.close(code=4401)
        return
    if not ws_origin_allowed(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept(subprotocol=accepted_ws_subprotocol(websocket))

    try:
        subscribe = AppUpdatesSubscribe.model_validate_json(
            await websocket.receive_text()
        )
    except (ValueError, WebSocketDisconnect):
        await websocket.close(code=4400)
        return

    authorized, user_id = await authorize_ws(
        websocket,
        access_token=subscribe.access_token,
    )
    if not authorized:
        await websocket.close(code=4401)
        return
    updates = get_app_update_bus()
    if updates is None:
        await websocket.close(code=1011)
        return

    try:
        async with updates.subscribe(user_id=user_id) as subscription:
            await updates.set_online(
                subscription, user_id=user_id, online=subscribe.online
            )
            await websocket.send_json(AppUpdatesReady().model_dump(mode="json"))
            incoming = asyncio.create_task(websocket.receive_text())
            outgoing = asyncio.create_task(updates.receive(subscription, timeout=20))
            try:
                while True:
                    done, _ = await asyncio.wait(
                        (incoming, outgoing), return_when=asyncio.FIRST_COMPLETED
                    )
                    if incoming in done:
                        activity = BackgroundWorkActivity.model_validate_json(
                            incoming.result()
                        )
                        await updates.set_online(
                            subscription, user_id=user_id, online=activity.online
                        )
                        incoming = asyncio.create_task(websocket.receive_text())
                    if outgoing in done:
                        update = outgoing.result()
                        await websocket.send_json(
                            (update or AppUpdatesHeartbeat()).model_dump(mode="json")
                        )
                        outgoing = asyncio.create_task(
                            updates.receive(subscription, timeout=20)
                        )
            finally:
                incoming.cancel()
                outgoing.cancel()
                await asyncio.gather(incoming, outgoing, return_exceptions=True)
    except (WebSocketDisconnect, asyncio.CancelledError):
        return
    except ValueError:
        with suppress(WebSocketDisconnect, RuntimeError):
            await websocket.close(code=4400)
        return
    except AppUpdateTransportError as exc:
        logger.warning(
            "app_updates_websocket_transport_failed",
            user_id=user_id,
            error=str(exc),
        )
        with suppress(WebSocketDisconnect, RuntimeError):
            await websocket.close(code=1011)
        return
    except RuntimeError:
        return
