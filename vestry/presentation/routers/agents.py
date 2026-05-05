"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

Chat runtime:
- /analyze/sse: Streaming analysis with native SSE
"""

from __future__ import annotations

import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from vestry.agents.ledger import proposal_runtime_context
from vestry.application.services.analysis import AnalysisService
from vestry.application.services.proposal_models import document_to_proposal_group_api
from vestry.application.services.proposals import ProposalVersionConflictError
from vestry.config import settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.logging import get_logger
from vestry.presentation.dependencies import (
    CurrentUser,
    get_analysis_service,
    get_current_user,
    get_langgraph_chat_service,
    get_memory_service,
    get_proposal_service,
    get_rag_store,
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
    ToolPermissionDecisionRequest,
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
                async for event in chat_service.stream(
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
                ):
                    yield _runtime_event_to_sse(event)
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
                async for event in chat_service.stream_edit(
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
                ):
                    yield _runtime_event_to_sse(event)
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
                async for event in chat_service.stream_regenerate(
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
                ):
                    yield _runtime_event_to_sse(event)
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
            async for event in chat_service.resolve_tool_permission_stream(
                session_id=body.session_id,
                call_id=body.call_id,
                approved=body.approved,
                actor=current_user.actor,
                user_id=current_user.actor,
                answers=body.answers,
            ):
                yield _runtime_event_to_sse(event)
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
    resolved = _resolve_provider_selection(body.provider, body.provider_model)

    logger.info(
        "provider_switched",
        provider=resolved.provider,
        provider_model=resolved.provider_model,
        source="frontend_config_panel",
    )
    return resolved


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
