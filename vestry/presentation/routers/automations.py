"""Authenticated HTTP endpoints for durable Automations and their review queue."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from vestry.application.services.automation_instruction_improvement import (
    AutomationInstructionImprover,
)
from vestry.automation.service import (
    AutomationConflictError,
    AutomationNotFoundError,
    AutomationService,
)
from vestry.automation.triggers import (
    apply_schedule_timezone,
    compile_trigger_description,
    describe_trigger_expression,
)
from vestry.automation.updates import (
    AutomationUpdatesHeartbeat,
    AutomationUpdatesReady,
    AutomationUpdatesSubscribe,
    AutomationUpdateTransportError,
    BackgroundWorkActivity,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.orchestrator.automation_capabilities import project_automation_capabilities
from vestry.orchestrator.tool_pool import ToolRegistry
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import (
    get_automation_service,
    get_automation_update_bus,
    get_provider_registry,
    get_tool_definition_registry,
)
from vestry.presentation.schemas.automations import (
    AutomationCreateRequest,
    AutomationInstructionImproveRequest,
    AutomationInstructionImproveResponse,
    AutomationListResponse,
    AutomationMemoryResponse,
    AutomationOverviewResponse,
    AutomationResponse,
    AutomationRunListResponse,
    AutomationRunResponse,
    AutomationToolCatalogItem,
    AutomationToolCatalogResponse,
    AutomationUnreadCountResponse,
    AutomationUpdateRequest,
    TriggerCompileRequest,
    TriggerCompileResponse,
)
from vestry.presentation.websocket_auth import (
    accepted_ws_subprotocol,
    authorize_ws,
    has_bearer_subprotocol,
    ws_origin_allowed,
)
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)
from vestry.runtime.providers.base import ProviderRegistry

router = APIRouter(dependencies=[Depends(get_current_user)])
updates_router = APIRouter()
logger = get_logger(__name__)


@updates_router.websocket("/automations/ws")
async def automation_updates_ws(websocket: WebSocket) -> None:
    """Push user-scoped projection invalidations after canonical state commits."""

    if has_bearer_subprotocol(websocket):
        await websocket.close(code=4401)
        return
    if not ws_origin_allowed(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept(subprotocol=accepted_ws_subprotocol(websocket))

    try:
        subscribe = AutomationUpdatesSubscribe.model_validate_json(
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
    updates = get_automation_update_bus()
    if updates is None:
        await websocket.close(code=1011)
        return

    try:
        async with updates.subscribe(user_id=user_id) as subscription:
            await updates.set_online(
                subscription, user_id=user_id, online=subscribe.online
            )
            await websocket.send_json(AutomationUpdatesReady().model_dump(mode="json"))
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
                            (update or AutomationUpdatesHeartbeat()).model_dump(
                                mode="json"
                            )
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
    except AutomationUpdateTransportError as exc:
        logger.warning(
            "automation_updates_websocket_transport_failed",
            user_id=user_id,
            error=str(exc),
        )
        with suppress(WebSocketDisconnect, RuntimeError):
            await websocket.close(code=1011)
        return
    except RuntimeError:
        return


@router.post(
    "/automations/triggers/compile",
    response_model=TriggerCompileResponse,
)
async def compile_automation_trigger(
    request: TriggerCompileRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> TriggerCompileResponse:
    if request.triggers is None and request.description is None:
        raise HTTPException(
            status_code=422,
            detail="description or triggers is required",
        )
    compile_timezone = current_user.timezone
    try:
        expression = (
            apply_schedule_timezone(
                request.triggers.model_dump(mode="json"),
                timezone=current_user.timezone,
            )
            if request.triggers is not None
            else compile_trigger_description(
                request.description or "",
                timezone=compile_timezone,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return TriggerCompileResponse(
        triggers=expression,
        preview=describe_trigger_expression(expression),
    )


def _require_automation_service(
    service: Annotated[AutomationService | None, Depends(get_automation_service)],
) -> AutomationService:
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Automation storage is unavailable",
        )
    return service


@router.post(
    "/automations",
    response_model=AutomationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_automation(
    request: AutomationCreateRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            automation = await service.create_automation(
                user_id=current_user.actor,
                name=request.name,
                instruction=request.instruction,
                meta=(
                    request.meta.model_dump(mode="json")
                    if request.meta is not None
                    else None
                ),
                triggers=apply_schedule_timezone(
                    request.triggers.model_dump(mode="json"),
                    timezone=current_user.timezone,
                ),
                execution_config=request.execution_config.model_dump(mode="json"),
            )
        return AutomationResponse.model_validate(automation)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc


@router.get("/automations", response_model=AutomationListResponse)
async def list_automations(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationListResponse:
    with ledger_owner_scope(current_user.actor):
        automations = await service.list_automations(user_id=current_user.actor)
    items = [AutomationResponse.model_validate(item) for item in automations]
    return AutomationListResponse(automations=items, total=len(items))


@router.get("/automations/overview", response_model=AutomationOverviewResponse)
async def read_automation_overview(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationOverviewResponse:
    with ledger_owner_scope(current_user.actor):
        automations, runs = await service.read_overview(user_id=current_user.actor)
    return AutomationOverviewResponse(
        automations=[AutomationResponse.model_validate(item) for item in automations],
        runs=[AutomationRunResponse.model_validate(item) for item in runs],
    )


@router.get(
    "/automations/tools/catalog",
    response_model=AutomationToolCatalogResponse,
)
async def get_automation_tools_catalog(
    registry: Annotated[ToolRegistry, Depends(get_tool_definition_registry)],
) -> AutomationToolCatalogResponse:
    """Return a safe, non-executing projection of Automation domain tools."""
    items = [
        AutomationToolCatalogItem.model_validate(item.model_payload())
        for item in project_automation_capabilities(registry.tool_defs)
    ]
    return AutomationToolCatalogResponse(items=items, total=len(items))


@router.post(
    "/automations/instructions/improve",
    response_model=AutomationInstructionImproveResponse,
)
async def improve_automation_instruction(
    request: AutomationInstructionImproveRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    provider_registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    registry: Annotated[ToolRegistry, Depends(get_tool_definition_registry)],
) -> AutomationInstructionImproveResponse:
    """Rewrite an unsaved instruction using the selected Automation context."""

    capabilities = project_automation_capabilities(registry.tool_defs)
    capability_by_name = {item.name: item for item in capabilities}
    selected_capabilities = [
        item
        for name in request.enabled_tool_names
        if (item := capability_by_name.get(name)) is not None
    ]
    capability_context = [
        f"{item.display_name}: {item.description}" for item in selected_capabilities
    ]
    skill_context = [
        skill_id.replace("-", " ").replace("_", " ") for skill_id in request.skill_ids
    ]

    try:
        credentials = await load_actor_provider_credentials(current_user.actor)
        with provider_credentials_scope(credentials):
            improved = await AutomationInstructionImprover(
                provider_registry=provider_registry
            ).improve(
                instruction=request.instruction,
                model_mode=request.model_mode,
                capability_context=capability_context,
                skill_context=skill_context,
                forbidden_capability_names=(item.name for item in capabilities),
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return AutomationInstructionImproveResponse(instruction=improved)


@router.get("/automations/{automation_id}", response_model=AutomationResponse)
async def get_automation(
    automation_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            automation = await service.get_automation(
                user_id=current_user.actor,
                automation_id=automation_id,
            )
        return AutomationResponse.model_validate(automation)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc


@router.get(
    "/automations/{automation_id}/memory",
    response_model=AutomationMemoryResponse,
)
async def get_automation_memory(
    automation_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationMemoryResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            content = await service.get_memory(
                user_id=current_user.actor,
                automation_id=automation_id,
            )
        return AutomationMemoryResponse(
            automation_id=automation_id,
            content=content,
        )
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/automations/{automation_id}/memory/reset",
    response_model=AutomationMemoryResponse,
)
async def reset_automation_memory(
    automation_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationMemoryResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            content = await service.reset_memory(
                user_id=current_user.actor,
                automation_id=automation_id,
            )
        return AutomationMemoryResponse(
            automation_id=automation_id,
            content=content,
        )
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.patch("/automations/{automation_id}", response_model=AutomationResponse)
async def update_automation(
    automation_id: UUID,
    request: AutomationUpdateRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            changes = request.model_dump(
                mode="json", exclude_unset=True, exclude_none=True
            )
            if "triggers" in changes:
                changes["triggers"] = apply_schedule_timezone(
                    changes["triggers"],
                    timezone=current_user.timezone,
                )
            automation = await service.update_automation(
                user_id=current_user.actor,
                automation_id=automation_id,
                changes=changes,
            )
        return AutomationResponse.model_validate(automation)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete(
    "/automations/{automation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_automation(
    automation_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> Response:
    try:
        with ledger_owner_scope(current_user.actor):
            await service.delete_automation(
                user_id=current_user.actor,
                automation_id=automation_id,
            )
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc


@router.post(
    "/automations/{automation_id}/run-now",
    response_model=AutomationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def run_automation_now(
    automation_id: UUID,
    request: Request,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationRunResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            run = await service.run_now(
                user_id=current_user.actor,
                automation_id=automation_id,
            )
        scheduler = getattr(request.app.state, "automation_scheduler", None)
        if scheduler is not None:
            scheduler.wake()
        return AutomationRunResponse.model_validate(run)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/automations/{automation_id}/pause",
    response_model=AutomationResponse,
)
async def pause_automation(
    automation_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            automation = await service.pause_automation(
                user_id=current_user.actor,
                automation_id=automation_id,
            )
        return AutomationResponse.model_validate(automation)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/automations/{automation_id}/resume",
    response_model=AutomationResponse,
)
async def resume_automation(
    automation_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            automation = await service.resume_automation(
                user_id=current_user.actor,
                automation_id=automation_id,
            )
        return AutomationResponse.model_validate(automation)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc
    except AutomationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get(
    "/automations/{automation_id}/runs",
    response_model=AutomationRunListResponse,
)
async def list_automation_runs(
    automation_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
    run_id: UUID | None = None,
) -> AutomationRunListResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            runs = await service.list_runs(
                user_id=current_user.actor,
                automation_id=automation_id,
                **({"run_id": run_id} if run_id is not None else {}),
            )
        items = [AutomationRunResponse.model_validate(run) for run in runs]
        return AutomationRunListResponse(runs=items, total=len(items))
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc


@router.get(
    "/automation-runs/unread-count",
    response_model=AutomationUnreadCountResponse,
)
async def count_unread_automation_runs(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationUnreadCountResponse:
    with ledger_owner_scope(current_user.actor):
        counts = await service.unread_counts(user_id=current_user.actor)
    return AutomationUnreadCountResponse(
        count=sum(counts.values()), by_automation=counts
    )
