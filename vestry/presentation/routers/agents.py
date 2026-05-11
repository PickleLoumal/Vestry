"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

Chat runtime:
- /analyze/sse: Streaming analysis with native SSE
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from vestry.agents.ledger import proposal_runtime_context
from vestry.application.services.analysis import AnalysisService
from vestry.application.services.proposal_models import document_to_proposal_group_api
from vestry.application.services.proposals import ProposalVersionConflictError
from vestry.config import settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.logging import get_logger
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_display import build_tool_result_display
from vestry.orchestrator.tool_pool import ToolPoolRequest, ToolRegistry
from vestry.presentation.dependencies import (
    CurrentUser,
    get_analysis_service,
    get_current_user,
    get_langgraph_chat_service,
    get_memory_service,
    get_proposal_service,
    get_rag_store,
    get_tool_definition_registry,
)
from vestry.presentation.schemas.agents import (
    ChatBranchEditRequest,
    ChatBranchRegenerateRequest,
    ChatStreamRequest,
    InteractionFeedbackRequest,
    InteractionFeedbackResponse,
    ProposalApproveAllRequest,
    ProposalApproveItemRequest,
    ProposalDecisionRequest,
    ProposalDecisionResponse,
    ProposalEditItemRequest,
    ProposalGroupResponse,
    ProposalResponse,
    ProviderSelectionRequest,
    ProviderSelectionResponse,
    SessionDeleteResponse,
    SessionTitleLookupRequest,
    SessionTitleLookupResponse,
    SessionTitleUpdate,
    ToolCatalogItem,
    ToolCatalogResponse,
    ToolExecuteRequest,
    ToolExecuteResponse,
    ToolPermissionDecisionRequest,
    ToolPermissionDecisionResponse,
    ToolResultMetadata,
)
from vestry.presentation.schemas.skills import (
    SkillCatalogItem,
    SkillCatalogResponse,
    UserSkillPreferencesResponse,
    UserSkillPreferencesUpdate,
)
from vestry.runtime import RunError, RunFailedEvent, RuntimeStreamEvent
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.skills.models import UserSkillPreferences
from vestry.runtime.skills.preferences import (
    load_user_skill_preferences,
    save_user_skill_preferences,
)
from vestry.runtime.skills.registry import get_skill_registry

logger = get_logger(__name__)
router = APIRouter()
_DEFAULT_RUNTIME_PROVIDER = "xai"
_TOOL_PLAYGROUND_REQUEST = ToolPoolRequest(route="tool_playground", mode="manual")


def _proposal_response(record: object) -> ProposalResponse:
    if hasattr(record, "model_dump"):
        payload = record.model_dump(mode="json")
    elif isinstance(record, dict):
        payload = record
    else:
        raise TypeError("Unsupported proposal payload")
    return ProposalResponse(**payload)


def _runtime_event_to_sse(event: RuntimeStreamEvent) -> str:
    payload = json.dumps(
        event.model_dump(mode="json", exclude_none=True),
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return f"event: {event.event}\ndata: {payload}\n\n"


async def _events_to_sse_with_waiting_heartbeat(
    events: AsyncIterable[RuntimeStreamEvent],
    *,
    heartbeat_seconds: float = 15.0,
) -> AsyncGenerator[str, None]:
    queue: asyncio.Queue[RuntimeStreamEvent | BaseException | None] = asyncio.Queue()

    async def pump() -> None:
        try:
            async for event in events:
                await queue.put(event)
        except Exception as exc:
            await queue.put(exc)
        finally:
            await queue.put(None)

    task = asyncio.create_task(pump())
    try:
        while True:
            try:
                item = await asyncio.wait_for(
                    queue.get(),
                    timeout=heartbeat_seconds,
                )
            except asyncio.TimeoutError:
                yield ": waiting\n\n"
                continue
            if item is None:
                return
            if isinstance(item, BaseException):
                raise item
            yield _runtime_event_to_sse(item)
    finally:
        task.cancel()


def _resolve_provider_selection(
    provider: str | None,
    provider_model: str | None,
) -> ProviderSelectionResponse:
    if provider == "gemini":
        resolved_provider = "gemini"
        default_model = settings.gemini_model
    else:
        resolved_provider = _DEFAULT_RUNTIME_PROVIDER
        default_model = settings.xai_reasoning_model

    resolved_model = provider_model.strip() if isinstance(provider_model, str) and provider_model.strip() else default_model
    return ProviderSelectionResponse(
        provider=resolved_provider,
        provider_model=resolved_model,
    )


def _evaluate_tool_bool(
    predicate: Any,
    context: ToolPoolRequest,
    *,
    default: bool,
) -> bool:
    if predicate is None:
        return default
    try:
        return bool(predicate(context))
    except Exception:
        return default


def _tool_is_read_only(tool_def: ToolDef) -> bool:
    return _evaluate_tool_bool(
        tool_def.semantics.is_read_only,
        _TOOL_PLAYGROUND_REQUEST,
        default=True,
    )


def _tool_is_destructive(tool_def: ToolDef) -> bool:
    return _evaluate_tool_bool(
        tool_def.semantics.is_destructive,
        _TOOL_PLAYGROUND_REQUEST,
        default=False,
    )


def _tool_disabled_reason(tool_def: ToolDef) -> str | None:
    if tool_def.is_native:
        return "Provider-native tools must run inside the model runtime."
    if tool_def.custom_handler is None:
        return "No local handler is registered for direct execution."
    if tool_def.name == "tool_result_fetch":
        return "Requires a live runtime session result reference."
    if not _tool_is_read_only(tool_def):
        return "This tool can write or mutate application state."
    if _tool_is_destructive(tool_def):
        return "This tool is marked destructive."
    if tool_def.semantics.requires_user_interaction:
        return "This tool requires an interactive chat resume flow."
    if tool_def.display.result_kind == "approval":
        return "Approval/proposal tools must run through the proposal UI."
    return None


def _tool_summary(tool_name: str, output: Any) -> str:
    if isinstance(output, dict):
        summary = output.get("summary")
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
    return f"Completed {tool_name}"


def _tool_status(output: Any) -> str:
    if isinstance(output, dict):
        if output.get("error") is True:
            return "error"
        if output.get("kind") in {"tool_error", "tool_cancelled", "tool_timeout"}:
            return "error"
    return "success"


def _tool_facts(output: Any) -> list[dict[str, Any]]:
    if not isinstance(output, dict):
        return []
    facts = output.get("facts")
    if not isinstance(facts, list):
        return []
    return [fact for fact in facts if isinstance(fact, dict)]


def _tool_result_metadata(tool_def: ToolDef) -> ToolResultMetadata:
    return ToolResultMetadata(
        output_schema=tool_def.results.output_schema,
        max_result_chars=tool_def.results.max_result_chars,
        persist_above_chars=tool_def.results.persist_above_chars,
        never_persist=tool_def.results.never_persist,
        reference_kind=tool_def.results.reference_kind,
        fetch_tool_name=tool_def.results.fetch_tool_name,
        extracts_facts=bool(tool_def.facts.extractors),
        fact_source_override=tool_def.facts.fact_source_override,
        default_summary=tool_def.facts.default_summary,
    )


def _tool_catalog_item(tool_def: ToolDef) -> ToolCatalogItem:
    disabled_reason = _tool_disabled_reason(tool_def)
    return ToolCatalogItem(
        name=tool_def.name,
        aliases=list(tool_def.semantics.aliases),
        description=tool_def.render_description(_TOOL_PLAYGROUND_REQUEST),
        input_schema=dict(tool_def.input_schema or {"type": "object", "properties": {}}),
        group=tool_def.display.group,
        user_facing_name=tool_def.display.user_facing_name or tool_def.name,
        collapse_kind=tool_def.display.collapse_kind,
        result_kind=tool_def.display.result_kind,
        is_native=tool_def.is_native,
        is_read_only=_tool_is_read_only(tool_def),
        is_destructive=_tool_is_destructive(tool_def),
        requires_user_interaction=tool_def.semantics.requires_user_interaction,
        should_defer=tool_def.semantics.should_defer,
        always_load=tool_def.semantics.always_load,
        is_executable=disabled_reason is None,
        disabled_reason=disabled_reason,
        result_metadata=_tool_result_metadata(tool_def),
    )


# =============================================================================
# Chat endpoints
# =============================================================================


@router.post(
    "/analyze/sse",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Server-sent stream of LangGraph runtime events.",
            "content": {
                "text/event-stream": {
                    "schema": {"$ref": "#/components/schemas/RuntimeStreamEvent"}
                }
            },
        }
    },
)
async def analyze_sse(
    chat_service: Annotated[LangGraphChatService, Depends(get_langgraph_chat_service)],
    body: ChatStreamRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> StreamingResponse:
    """
    LangGraph-native SSE analysis stream.
    """
    resolved_selection = _resolve_provider_selection(body.provider, body.provider_model)
    logger.info(
        "sse_request_received",
        provider=resolved_selection.provider,
        provider_model=resolved_selection.provider_model,
        query_preview=body.query[:50],
    )

    async def generate():
        try:
            with proposal_runtime_context(
                session_id=body.session_id,
                actor=current_user.actor,
            ):
                stream = chat_service.stream(
                    query=body.query,
                    session_id=body.session_id,
                    provider=resolved_selection.provider,
                    provider_model=resolved_selection.provider_model,
                    actor=current_user.actor,
                    user_id=current_user.actor,
                    current_route=body.current_route,
                    active_ledger_id=body.active_ledger_id,
                    enable_web_search=body.enable_web_search,
                    expected_active_tip_interaction_id=body.expected_active_tip_interaction_id,
                    mentions=[
                        mention.model_dump(mode="json", exclude_none=True)
                        for mention in body.mentions
                    ],
                )
                async for chunk in _events_to_sse_with_waiting_heartbeat(stream):
                    yield chunk
        except Exception as exc:
            logger.exception("langgraph_sse_route_failed", error=str(exc))
            yield _runtime_event_to_sse(
                RunFailedEvent(
                    run_id=str(uuid.uuid4()),
                    sequence=0,
                    error=RunError(
                        code="ROUTER_STREAM_FAILED",
                        message=str(exc).strip() or "LangGraph chat stream failed",
                        retryable=True,
                    ),
                )
            )

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post(
    "/sessions/{session_id}/interactions/{interaction_id}/edit/sse",
    response_class=StreamingResponse,
)
async def edit_interaction_sse(
    session_id: str,
    interaction_id: str,
    chat_service: Annotated[LangGraphChatService, Depends(get_langgraph_chat_service)],
    body: ChatBranchEditRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> StreamingResponse:
    resolved_selection = _resolve_provider_selection(body.provider, body.provider_model)
    logger.info(
        "edit_sse_request_received",
        provider=resolved_selection.provider,
        provider_model=resolved_selection.provider_model,
        session_id=session_id,
        interaction_id=interaction_id,
        query_preview=body.query[:50],
    )

    async def generate():
        try:
            with proposal_runtime_context(session_id=session_id, actor=current_user.actor):
                stream = chat_service.stream_edit(
                    session_id=session_id,
                    interaction_id=interaction_id,
                    query=body.query,
                    provider=resolved_selection.provider,
                    provider_model=resolved_selection.provider_model,
                    actor=current_user.actor,
                    user_id=current_user.actor,
                    current_route=body.current_route,
                    active_ledger_id=body.active_ledger_id,
                    enable_web_search=body.enable_web_search,
                    expected_active_tip_interaction_id=body.expected_active_tip_interaction_id,
                    mentions=[
                        mention.model_dump(mode="json", exclude_none=True)
                        for mention in body.mentions
                    ],
                )
                async for chunk in _events_to_sse_with_waiting_heartbeat(stream):
                    yield chunk
        except Exception as exc:
            logger.exception("langgraph_edit_sse_route_failed", error=str(exc))
            yield _runtime_event_to_sse(
                RunFailedEvent(
                    run_id=str(uuid.uuid4()),
                    sequence=0,
                    error=RunError(
                        code="ROUTER_STREAM_FAILED",
                        message=str(exc).strip() or "LangGraph edit stream failed",
                        retryable=True,
                    ),
                )
            )

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post(
    "/sessions/{session_id}/interactions/{interaction_id}/regenerate/sse",
    response_class=StreamingResponse,
)
async def regenerate_interaction_sse(
    session_id: str,
    interaction_id: str,
    chat_service: Annotated[LangGraphChatService, Depends(get_langgraph_chat_service)],
    body: ChatBranchRegenerateRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> StreamingResponse:
    resolved_selection = _resolve_provider_selection(body.provider, body.provider_model)
    logger.info(
        "regenerate_sse_request_received",
        provider=resolved_selection.provider,
        provider_model=resolved_selection.provider_model,
        session_id=session_id,
        interaction_id=interaction_id,
    )

    async def generate():
        try:
            with proposal_runtime_context(session_id=session_id, actor=current_user.actor):
                stream = chat_service.stream_regenerate(
                    session_id=session_id,
                    interaction_id=interaction_id,
                    provider=resolved_selection.provider,
                    provider_model=resolved_selection.provider_model,
                    actor=current_user.actor,
                    user_id=current_user.actor,
                    current_route=body.current_route,
                    active_ledger_id=body.active_ledger_id,
                    enable_web_search=body.enable_web_search,
                    expected_active_tip_interaction_id=body.expected_active_tip_interaction_id,
                )
                async for chunk in _events_to_sse_with_waiting_heartbeat(stream):
                    yield chunk
        except Exception as exc:
            logger.exception("langgraph_regenerate_sse_route_failed", error=str(exc))
            yield _runtime_event_to_sse(
                RunFailedEvent(
                    run_id=str(uuid.uuid4()),
                    sequence=0,
                    error=RunError(
                        code="ROUTER_STREAM_FAILED",
                        message=str(exc).strip() or "LangGraph regenerate stream failed",
                        retryable=True,
                    ),
                )
            )

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post(
    "/tool-permissions/resolve",
    response_model=ToolPermissionDecisionResponse,
)
async def resolve_tool_permission(
    chat_service: Annotated[LangGraphChatService, Depends(get_langgraph_chat_service)],
    body: ToolPermissionDecisionRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> ToolPermissionDecisionResponse:
    try:
        result = await chat_service.resolve_tool_permission(
            session_id=body.session_id,
            call_id=body.call_id,
            approved=body.approved,
            actor=current_user.actor,
            user_id=current_user.actor,
            answers=body.answers,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("tool_permission_json_resolution_failed", error=str(exc))
        raise HTTPException(
            status_code=500,
            detail=str(exc).strip() or "Tool permission resolution failed",
        ) from exc
    return ToolPermissionDecisionResponse(**result)


@router.post(
    "/tool-permissions/resolve/sse",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Server-sent stream for tool permission continuations.",
            "content": {
                "text/event-stream": {
                    "schema": {"$ref": "#/components/schemas/RuntimeStreamEvent"}
                }
            },
        }
    },
)
async def resolve_tool_permission_sse(
    chat_service: Annotated[LangGraphChatService, Depends(get_langgraph_chat_service)],
    body: ToolPermissionDecisionRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> StreamingResponse:
    async def generate():
        try:
            stream = chat_service.resolve_tool_permission_stream(
                session_id=body.session_id,
                call_id=body.call_id,
                approved=body.approved,
                actor=current_user.actor,
                user_id=current_user.actor,
                answers=body.answers,
            )
            async for chunk in _events_to_sse_with_waiting_heartbeat(stream):
                yield chunk
        except Exception as exc:
            logger.exception("tool_permission_resolution_failed", error=str(exc))
            yield _runtime_event_to_sse(
                RunFailedEvent(
                    run_id=str(uuid.uuid4()),
                    sequence=0,
                    error=RunError(
                        code="TOOL_PERMISSION_RESOLUTION_FAILED",
                        message=str(exc).strip() or "Tool permission resolution failed",
                        retryable=True,
                    ),
                )
            )

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post(
    "/approve",
    response_model=ProposalDecisionResponse,
)
async def approve_proposal(
    body: ProposalDecisionRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
) -> ProposalDecisionResponse:
    """
    Approve or reject a pending ledger proposal.
    """
    try:
        if body.approved:
            proposal = await proposal_service.approve_proposal(
                body.proposal_id,
                actor=current_user.actor,
            )
        else:
            proposal = await proposal_service.reject_proposal(
                body.proposal_id,
                actor=current_user.actor,
            )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return ProposalDecisionResponse(proposal=_proposal_response(proposal))


@router.get(
    "/proposal-groups/{group_id}",
    response_model=ProposalGroupResponse,
)
async def get_proposal_group(
    group_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    get_doc = getattr(proposal_service, "get_group_document", None)
    if not callable(get_doc):
        raise HTTPException(status_code=503, detail="Proposal groups are not available")
    doc = await get_doc(group_id)  # type: ignore[misc]
    if doc is None or getattr(doc, "actor", None) != current_user.actor:
        raise HTTPException(status_code=404, detail="Proposal group not found")
    return ProposalGroupResponse(
        proposal_group=document_to_proposal_group_api(doc),
    )


@router.post(
    "/proposal-groups/{group_id}/approve-all",
    response_model=ProposalGroupResponse,
)
async def approve_all_proposal_group(
    group_id: str,
    body: ProposalApproveAllRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    approve_all = getattr(proposal_service, "approve_all", None)
    if not callable(approve_all):
        raise HTTPException(status_code=503, detail="Proposal groups are not available")
    try:
        doc = await approve_all(  # type: ignore[misc]
            group_id,
            actor=current_user.actor,
            expected_version=body.expected_version,
        )
        if getattr(doc, "actor", current_user.actor) != current_user.actor:
            raise KeyError(group_id)
    except ProposalVersionConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "version_conflict",
                "proposal_group": document_to_proposal_group_api(exc.document),
            },
        )  # type: ignore[return-value]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return ProposalGroupResponse(proposal_group=document_to_proposal_group_api(doc))


@router.post(
    "/proposal-groups/{group_id}/reject-all",
    response_model=ProposalGroupResponse,
)
async def reject_all_proposal_group(
    group_id: str,
    body: ProposalApproveAllRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    reject_all = getattr(proposal_service, "reject_all", None)
    if not callable(reject_all):
        raise HTTPException(status_code=503, detail="Proposal groups are not available")
    try:
        doc = await reject_all(  # type: ignore[misc]
            group_id,
            actor=current_user.actor,
            expected_version=body.expected_version,
        )
        if getattr(doc, "actor", current_user.actor) != current_user.actor:
            raise KeyError(group_id)
    except ProposalVersionConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "version_conflict",
                "proposal_group": document_to_proposal_group_api(exc.document),
            },
        )  # type: ignore[return-value]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return ProposalGroupResponse(proposal_group=document_to_proposal_group_api(doc))


@router.post(
    "/proposal-groups/{group_id}/items/{item_id}/approve",
    response_model=ProposalGroupResponse,
)
async def approve_proposal_group_item(
    group_id: str,
    item_id: str,
    body: ProposalApproveItemRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    approve_item = getattr(proposal_service, "approve_item", None)
    if not callable(approve_item):
        raise HTTPException(status_code=503, detail="Proposal groups are not available")
    try:
        doc = await approve_item(  # type: ignore[misc]
            group_id,
            item_id,
            actor=current_user.actor,
            expected_version=body.expected_version,
            patch=body.patch,
            supersede_pending_siblings=body.supersede_pending_siblings,
        )
        if getattr(doc, "actor", current_user.actor) != current_user.actor:
            raise KeyError(group_id)
    except ProposalVersionConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "version_conflict",
                "proposal_group": document_to_proposal_group_api(exc.document),
            },
        )  # type: ignore[return-value]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return ProposalGroupResponse(proposal_group=document_to_proposal_group_api(doc))


@router.patch(
    "/proposal-groups/{group_id}/items/{item_id}",
    response_model=ProposalGroupResponse,
)
async def edit_proposal_group_item(
    group_id: str,
    item_id: str,
    body: ProposalEditItemRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    edit_item = getattr(proposal_service, "edit_item", None)
    if not callable(edit_item):
        raise HTTPException(status_code=503, detail="Proposal groups are not available")
    try:
        doc = await edit_item(  # type: ignore[misc]
            group_id,
            item_id,
            patch=body.patch,
            expected_version=body.expected_version,
        )
        if getattr(doc, "actor", current_user.actor) != current_user.actor:
            raise KeyError(group_id)
    except ProposalVersionConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "version_conflict",
                "proposal_group": document_to_proposal_group_api(exc.document),
            },
        )  # type: ignore[return-value]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return ProposalGroupResponse(proposal_group=document_to_proposal_group_api(doc))


@router.post(
    "/provider",
    response_model=ProviderSelectionResponse,
)
async def switch_provider(
    body: ProviderSelectionRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> ProviderSelectionResponse:
    """
    Resolve provider + provider-native model for the LangGraph chat runtime.
    """
    del current_user
    resolved = _resolve_provider_selection(body.provider, body.provider_model)

    logger.info(
        "provider_switched",
        provider=resolved.provider,
        provider_model=resolved.provider_model,
        source="frontend_config_panel",
    )
    return resolved


# =============================================================================
# Tool playground (catalog + read-only execution)
# =============================================================================


@router.get(
    "/tools/catalog",
    response_model=ToolCatalogResponse,
)
async def get_tools_catalog(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    registry: Annotated[ToolRegistry, Depends(get_tool_definition_registry)],
) -> ToolCatalogResponse:
    """List all registered runtime tools for the authenticated actor."""

    del current_user
    items = sorted(
        (_tool_catalog_item(tool_def) for tool_def in registry.tool_defs),
        key=lambda item: (item.group, item.user_facing_name.lower(), item.name),
    )
    return ToolCatalogResponse(items=items)


@router.post(
    "/tools/execute",
    response_model=ToolExecuteResponse,
)
async def execute_tool_playground(
    body: ToolExecuteRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    registry: Annotated[ToolRegistry, Depends(get_tool_definition_registry)],
) -> ToolExecuteResponse:
    """Execute a registered read-only local tool outside the model runtime."""

    del current_user
    tool_def = registry.get(body.tool_name.strip())
    if tool_def is None:
        raise HTTPException(status_code=404, detail="Tool is not registered.")

    disabled_reason = _tool_disabled_reason(tool_def)
    if disabled_reason is not None:
        raise HTTPException(status_code=403, detail=disabled_reason)

    handler = tool_def.custom_handler
    if handler is None:
        raise HTTPException(
            status_code=403,
            detail="No local handler is registered for direct execution.",
        )

    arguments = dict(body.arguments)
    validator = tool_def.permissions.validate_input
    if validator is not None:
        try:
            arguments = validator(arguments)
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Tool arguments failed validation: {exc}",
            ) from exc

    started_at = time.perf_counter()
    try:
        output = await handler(arguments)
    except Exception as exc:
        output = {
            "error": True,
            "summary": f"Tool failed: {exc.__class__.__name__}: {exc}",
        }
    duration_ms = int((time.perf_counter() - started_at) * 1000)
    summary = _tool_summary(tool_def.name, output)
    status = _tool_status(output)
    return ToolExecuteResponse(
        tool_name=tool_def.name,
        status=status,
        duration_ms=duration_ms,
        summary=summary,
        output=output,
        display=build_tool_result_display(
            tool_def,
            tool_name=tool_def.name,
            summary=summary,
            output=output,
            status=status,
        ),
        facts=_tool_facts(output),
    )


@router.get(
    "/sessions",
    response_model=list[str],
)
async def get_sessions(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    limit: int = 100,
) -> list[str]:
    """
    Get list of active session IDs.

    Returns:
        List of session IDs ordered by most recent activity.
    """
    return await service.get_sessions(limit=limit, user_id=current_user.actor)


@router.post(
    "/session-titles",
    response_model=SessionTitleLookupResponse,
)
async def lookup_session_titles(
    body: SessionTitleLookupRequest,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SessionTitleLookupResponse:
    """Return persisted custom titles for the requested session ids."""
    titles = await service.get_session_titles(body.session_ids, user_id=current_user.actor)
    return SessionTitleLookupResponse(titles=titles)


@router.patch(
    "/sessions/{session_id}",
)
async def patch_session(
    session_id: str,
    body: SessionTitleUpdate,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> dict[str, str]:
    """Set the user-visible title for a chat session."""
    await service.set_session_title(session_id, body.title.strip(), user_id=current_user.actor)
    return {"status": "ok"}


@router.delete(
    "/sessions/{session_id}",
    response_model=SessionDeleteResponse,
)
async def delete_session(
    session_id: str,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SessionDeleteResponse:
    """Delete all stored messages and metadata for a session."""
    deleted = await service.delete_session(session_id, user_id=current_user.actor)
    return SessionDeleteResponse(deleted=deleted)


@router.get(
    "/sessions/{session_id}/history",
)
async def get_session_history(
    session_id: str,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    limit: int = 50,
) -> list[dict]:
    """
    Get conversation history for a specific session.

    Returns:
        List of interactions (query + response_summary) ordered by time.
    """
    return await service.get_session_history(
        session_id=session_id,
        limit=limit,
        user_id=current_user.actor,
    )


@router.put(
    "/sessions/{session_id}/interactions/{interaction_id}/feedback",
    response_model=InteractionFeedbackResponse,
)
async def set_interaction_feedback(
    session_id: str,
    interaction_id: str,
    body: InteractionFeedbackRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
    rag_store: Annotated[object | None, Depends(get_rag_store)],
) -> InteractionFeedbackResponse:
    """Persist thumbs feedback and sync user-validated success-case learning."""
    if memory_service is None:
        raise HTTPException(status_code=503, detail="Memory service unavailable")

    try:
        interaction = await memory_service.set_interaction_feedback(
            session_id=session_id,
            interaction_id=interaction_id,
            actor=current_user.actor,
            vote=body.vote,
            user_id=current_user.actor,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Interaction not found") from exc

    if rag_store is not None:
        try:
            if body.vote == 1 and hasattr(rag_store, "upsert_validated_success_case"):
                await rag_store.upsert_validated_success_case(interaction)
            elif hasattr(rag_store, "mark_success_case_validation"):
                await rag_store.mark_success_case_validation(
                    interaction_id=interaction_id,
                    validated=False,
                )
        except Exception as exc:
            logger.warning(
                "interaction_feedback_success_case_sync_failed",
                interaction_id=interaction_id,
                vote=body.vote,
                error=str(exc),
            )

    return InteractionFeedbackResponse(
        interaction_id=interaction.interaction_id,
        session_id=interaction.session_id,
        feedback_vote=interaction.feedback_vote,
    )


# =============================================================================
# Runtime skills (catalog + preferences)
# =============================================================================


@router.get(
    "/skills/catalog",
    response_model=SkillCatalogResponse,
)
async def get_skills_catalog(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> SkillCatalogResponse:
    """List built-in skills with effective enablement for this actor (no filesystem paths)."""
    registry = get_skill_registry()
    prefs = await load_user_skill_preferences(memory_service, actor=current_user.actor)
    items: list[SkillCatalogItem] = []
    for manifest in registry.manifests_in_listing_order():
        items.append(
            SkillCatalogItem(
                id=manifest.id,
                display_name=manifest.display_name,
                description=manifest.description,
                when_to_use=manifest.when_to_use,
                allowed_tools=list(manifest.allowed_tools),
                enabled_by_default=manifest.enabled_by_default,
                user_enabled=prefs.is_enabled(manifest.id, manifest),
            )
        )
    return SkillCatalogResponse(items=items)


@router.get(
    "/skills/preferences",
    response_model=UserSkillPreferencesResponse,
)
async def get_skills_preferences(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> UserSkillPreferencesResponse:
    prefs = await load_user_skill_preferences(memory_service, actor=current_user.actor)
    return UserSkillPreferencesResponse(
        disabled_ids=sorted(prefs.disabled_ids),
        version=prefs.version,
    )


@router.put(
    "/skills/preferences",
    response_model=UserSkillPreferencesResponse,
)
async def put_skills_preferences(
    body: UserSkillPreferencesUpdate,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> UserSkillPreferencesResponse:
    if memory_service is None:
        raise HTTPException(
            status_code=503,
            detail="Memory service is unavailable; cannot persist skill preferences.",
        )
    prefs = UserSkillPreferences(
        disabled_ids=frozenset(body.disabled_ids),
        version=1,
    )
    await save_user_skill_preferences(memory_service, actor=current_user.actor, prefs=prefs)
    return UserSkillPreferencesResponse(
        disabled_ids=sorted(prefs.disabled_ids),
        version=prefs.version,
    )
