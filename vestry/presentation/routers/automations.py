"""Authenticated HTTP endpoints for durable Automations and their review queue."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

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
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_pool import ToolPoolRequest, ToolRegistry
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import (
    get_automation_service,
    get_tool_definition_registry,
)
from vestry.presentation.schemas.automations import (
    AutomationCreateRequest,
    AutomationListResponse,
    AutomationMemoryResponse,
    AutomationResponse,
    AutomationRunListResponse,
    AutomationRunResponse,
    AutomationToolCatalogItem,
    AutomationToolCatalogResponse,
    AutomationUpdateRequest,
    GrantInferenceRequest,
    GrantInferenceResponse,
    TriggerCompileRequest,
    TriggerCompileResponse,
)

router = APIRouter(dependencies=[Depends(get_current_user)])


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
                triggers=apply_schedule_timezone(
                    request.triggers.model_dump(mode="json"),
                    timezone=current_user.timezone,
                ),
                execution_config=request.execution_config.model_dump(mode="json"),
                grants=[grant.model_dump(mode="json") for grant in request.grants],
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


@router.post(
    "/automations/grants/infer",
    response_model=GrantInferenceResponse,
)
async def infer_automation_grants(
    request: GrantInferenceRequest,
) -> GrantInferenceResponse:
    # Expand the explicitly selected capability names into a confirmation
    # draft. Persisting grants still requires the caller to send that confirmed
    # list in create/update, and runtime policy intersects the snapshot with
    # global denies and tool-level validation.
    names = tuple(
        dict.fromkeys(
            name.strip()
            for name in request.enabled_tool_names
            if isinstance(name, str) and name.strip()
        )
    )
    return GrantInferenceResponse(
        grants=[
            {"tool_name": name, "actions": ["invoke"], "scope": {}}
            for name in names
        ],
        requires_confirmation=True,
    )


_INTERNAL_AUTOMATION_TOOL_NAMES = frozenset(
    {"Skill", "tool_search", "tool_result_fetch"}
)


def _automation_tool_catalog_item(
    tool_def: ToolDef,
    *,
    request: ToolPoolRequest,
) -> AutomationToolCatalogItem:
    description = tool_def.display.search_hint or tool_def.render_description(request)
    capability_kind = tool_def.display.capability_kind
    if capability_kind is None:
        raise ValueError(f"tool {tool_def.name!r} is missing capability metadata")
    try:
        is_read_only = bool(tool_def.semantics.is_read_only(request))
    except Exception:
        is_read_only = False
    is_enabled = True
    predicate = tool_def.semantics.is_enabled
    if predicate is not None:
        try:
            is_enabled = bool(predicate(request))
        except Exception:
            is_enabled = False
    return AutomationToolCatalogItem(
        name=tool_def.name,
        display_name=tool_def.display.user_facing_name or tool_def.name,
        description=description,
        group=tool_def.display.group,
        capability_kind=capability_kind,
        interaction_kind=tool_def.display.interaction_kind,
        activity_surface=tool_def.display.activity_surface,
        result_surface=tool_def.display.result_surface,
        is_read_only=is_read_only,
        requires_user_interaction=tool_def.semantics.requires_user_interaction,
        is_executable=tool_def.custom_handler is not None and is_enabled,
    )


@router.get(
    "/automations/tools/catalog",
    response_model=AutomationToolCatalogResponse,
)
async def get_automation_tools_catalog(
    registry: Annotated[ToolRegistry, Depends(get_tool_definition_registry)],
) -> AutomationToolCatalogResponse:
    """Return a safe, non-executing projection of Automation domain tools."""
    request = ToolPoolRequest(route="/automations", mode="automation")
    items = [
        _automation_tool_catalog_item(tool_def, request=request)
        for tool_def in registry.tool_defs
        if tool_def.name not in _INTERNAL_AUTOMATION_TOOL_NAMES
        and not tool_def.is_native
    ]
    items.sort(key=lambda item: (item.group, item.display_name.lower(), item.name))
    return AutomationToolCatalogResponse(items=items, total=len(items))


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
) -> AutomationRunListResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            runs = await service.list_runs(
                user_id=current_user.actor,
                automation_id=automation_id,
            )
        items = [AutomationRunResponse.model_validate(run) for run in runs]
        return AutomationRunListResponse(runs=items, total=len(items))
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation not found") from exc


@router.get("/automation-runs", response_model=AutomationRunListResponse)
async def list_automation_review_runs(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
    review: Annotated[Literal["unread", "all"], Query()] = "unread",
) -> AutomationRunListResponse:
    with ledger_owner_scope(current_user.actor):
        runs = await service.list_review_runs(
            user_id=current_user.actor,
            unread_only=review == "unread",
        )
    items = [AutomationRunResponse.model_validate(run) for run in runs]
    return AutomationRunListResponse(runs=items, total=len(items))


@router.post(
    "/automation-runs/{run_id}/mark-reviewed",
    response_model=AutomationRunResponse,
)
async def mark_automation_run_reviewed(
    run_id: UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AutomationService, Depends(_require_automation_service)],
) -> AutomationRunResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            run = await service.mark_run_reviewed(
                user_id=current_user.actor,
                run_id=run_id,
            )
        return AutomationRunResponse.model_validate(run)
    except AutomationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Automation run not found") from exc
