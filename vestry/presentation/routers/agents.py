"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

Chat runtime:
- /ws: WebSocket session-actor transport (VES-168). User turns, branch
  edit/regenerate, tool-permission resolution, and proposal approve/reject are
  typed WS ops; legacy SSE/JSON chat endpoints were removed in the hard cut.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import time
import uuid
from collections.abc import Mapping
from typing import Annotated, Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.posthoc_verification import (
    PostHocAnswerNotAttributed,
    PostHocInteractionNotFound,
    PostHocVerificationService,
)
from vestry.application.services.proposal_models import document_to_proposal_group_api
from vestry.application.services.proposals import ProposalVersionConflictError
from vestry.application.services.session_history import SessionHistoryUnavailable
from vestry.application.services.session_read_state import SessionReadStateService
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.posthoc_verification import (
    POSTHOC_ALGORITHM_VERSION,
    PostHocVerificationRecord,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.config import settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_display import build_tool_result_display
from vestry.orchestrator.tool_outcome import ToolOutcomeAdapter
from vestry.orchestrator.tool_pool import ToolPoolRequest, ToolRegistry
from vestry.orchestrator.tool_result_store import project_model_output
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.attributed_answer import (
    bind_attributed_answer_handler,
)
from vestry.presentation.dependencies import (
    CurrentUser,
    get_analysis_service,
    get_current_user,
    get_memory_service,
    get_proposal_service,
    get_rag_store,
    get_session_manager,
    get_session_read_state_service,
    get_tool_definition_registry,
)
from vestry.presentation.dependencies.auth import (
    USER_SESSION_COOKIE_NAME,
    issue_tool_attribution_token,
    verify_tool_attribution_token,
)
from vestry.presentation.schemas.agents import (
    AccountingJobKindSummaryResponse,
    InteractionFeedbackRequest,
    InteractionFeedbackResponse,
    ProposalApproveAllRequest,
    ProposalApproveItemRequest,
    ProposalEditItemRequest,
    ProposalGroupResponse,
    ProposalRejectItemRequest,
    ProviderSelectionRequest,
    ProviderSelectionResponse,
    RunAccountingBarrierResponse,
    SessionDeleteResponse,
    SessionOrganizationResponse,
    SessionOrganizationUpdate,
    SessionReadStateResponse,
    SessionReadStateUpdate,
    SessionSummary,
    SessionTitleLookupRequest,
    SessionTitleLookupResponse,
    SessionTitleUpdate,
    ToolCatalogItem,
    ToolCatalogResponse,
    ToolExecuteRequest,
    ToolExecuteResponse,
    ToolResultMetadata,
)
from vestry.presentation.schemas.model_preferences import (
    ModelOptionSchema,
    ModelPreferencesResponse,
    ModelPreferencesUpdate,
    ModelSlotStateSchema,
)
from vestry.presentation.schemas.skills import (
    SkillCatalogItem,
    SkillCatalogResponse,
    SkillSourceFileResponse,
    UserSkillPreferencesResponse,
    UserSkillPreferencesUpdate,
)
from vestry.presentation.schemas.ws import (
    CLIENT_OP_ADAPTER,
    InterruptOpModel,
    LatencyObservationOpModel,
    ProposalDecisionOpModel,
    SubscribeOp,
    ToolPermissionOpModel,
    UserTurnOpModel,
)
from vestry.runtime.accounting_barrier import (
    ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT,
    ACCOUNTING_BARRIER_CONTRACT_VERSION,
    AccountingBarrierNotFound,
    accounting_barrier_store_for,
)
from vestry.runtime.model_routing import (
    MODEL_OPTIONS,
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    get_slot_definition,
    load_user_model_preferences,
    resolve_all,
    save_user_model_preferences,
)
from vestry.runtime.skills.models import UserSkillPreferences
from vestry.runtime.skills.preferences import (
    load_user_skill_preferences,
    save_user_skill_preferences,
)
from vestry.runtime.skills.registry import get_skill_registry
from vestry.runtime.skills.visibility import user_visible_skill_manifests

logger = get_logger(__name__)
router = APIRouter()
_DEFAULT_RUNTIME_PROVIDER = "xai"
_TOOL_PLAYGROUND_REQUEST = ToolPoolRequest(route="tool_playground", mode="manual")


def _resolve_provider_selection(
    provider: str | None,
    provider_model: str | None,
) -> ProviderSelectionResponse:
    resolved_provider = provider or _DEFAULT_RUNTIME_PROVIDER
    default_models = {
        "xai": settings.xai_reasoning_model,
        "gemini": settings.gemini_model,
        "glm": settings.glm_model,
        "deepseek": settings.deepseek_model,
        "qwen": settings.qwen_model,
    }
    default_model = default_models[resolved_provider]

    resolved_model = (
        provider_model.strip()
        if isinstance(provider_model, str) and provider_model.strip()
        else default_model
    )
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
    if tool_def.display.interaction_kind in {"permission", "proposal", "question"}:
        return "Approval/proposal tools must run through the proposal UI."
    return None


def _tool_status(output: Any) -> str:
    if isinstance(output, dict):
        if output.get("error") is True:
            return "error"
        if output.get("kind") in {"tool_error", "tool_cancelled", "tool_timeout"}:
            return "error"
    return "success"


def _tool_materialized_evidence(output: Any) -> list[MaterializedToolEvidence]:
    return [
        MaterializedToolEvidence.model_validate_json(
            json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        )
        for item in ToolOutcomeAdapter.evidence(output) or []
    ]


def _tool_result_metadata(tool_def: ToolDef) -> ToolResultMetadata:
    return ToolResultMetadata(
        output_schema=tool_def.results.output_schema,
        max_result_chars=tool_def.results.max_result_chars,
        persist_above_chars=tool_def.results.persist_above_chars,
        never_persist=tool_def.results.never_persist,
        reference_kind=tool_def.results.reference_kind,
        fetch_tool_name=tool_def.results.fetch_tool_name,
        emits_evidence=bool(tool_def.evidence.extractors),
        evidence_source_override=tool_def.evidence.source_override,
        default_summary=tool_def.evidence.default_summary,
    )


def _require_tool_playground_admin(current_user: CurrentUser) -> None:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="Admin privileges are required to execute tools.",
        )


def _tool_catalog_item(tool_def: ToolDef) -> ToolCatalogItem:
    disabled_reason = _tool_disabled_reason(tool_def)
    capability_kind = tool_def.display.capability_kind
    if capability_kind is None:
        raise ValueError(f"tool {tool_def.name!r} is missing capability metadata")
    return ToolCatalogItem(
        name=tool_def.name,
        aliases=list(tool_def.semantics.aliases),
        description=tool_def.render_description(_TOOL_PLAYGROUND_REQUEST),
        input_schema=dict(
            tool_def.input_schema or {"type": "object", "properties": {}}
        ),
        group=tool_def.display.group,
        user_facing_name=tool_def.display.user_facing_name or tool_def.name,
        capability_kind=capability_kind,
        interaction_kind=tool_def.display.interaction_kind,
        activity_surface=tool_def.display.activity_surface,
        result_surface=tool_def.display.result_surface,
        collapse_kind=tool_def.display.collapse_kind,
        result_kind=tool_def.display.result_kind,
        is_native=tool_def.is_native,
        is_read_only=_tool_is_read_only(tool_def),
        is_destructive=_tool_is_destructive(tool_def),
        requires_user_interaction=tool_def.semantics.requires_user_interaction,
        tool_ref=tool_def.tool_ref,
        namespace=tool_def.catalog.namespace,
        contract_version=tool_def.catalog.contract_version,
        schema_digest=tool_def.schema_digest,
        exposure=tool_def.catalog.exposure,
        readiness=tool_def.catalog.readiness,
        is_executable=disabled_reason is None,
        disabled_reason=disabled_reason,
        result_metadata=_tool_result_metadata(tool_def),
    )


# =============================================================================
# WebSocket session actor endpoint (VES-168)
# =============================================================================

_WS_MARKER_SUBPROTOCOL = "vestry.v1"
_WS_WORK_ACTIVITY_CAPABILITY = "work_activity"


def _parse_ws_subprotocols(websocket: WebSocket) -> list[str]:
    raw = websocket.headers.get("sec-websocket-protocol", "")
    return [part.strip() for part in raw.split(",") if part.strip()]


def _accepted_ws_subprotocol(websocket: WebSocket) -> str | None:
    offered = _parse_ws_subprotocols(websocket)
    return _WS_MARKER_SUBPROTOCOL if _WS_MARKER_SUBPROTOCOL in offered else None


def _has_legacy_bearer_subprotocol(websocket: WebSocket) -> bool:
    return any(
        proto.startswith("bearer.") for proto in _parse_ws_subprotocols(websocket)
    )


def _is_local_ws_origin(origin: str) -> bool:
    try:
        parsed = urlparse(origin)
    except Exception:
        return False
    return parsed.hostname in {"localhost", "127.0.0.1", "::1"}


def _ws_origin_allowed(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    if settings.is_local_app_runtime:
        return bool(origin) and origin in set(settings.cors_allowed_origins)
    if not origin:
        return True
    if _is_local_ws_origin(origin):
        return True
    return origin in set(settings.cors_allowed_origins)


def _desktop_startup_token_valid(websocket: WebSocket) -> bool:
    if not settings.is_local_app_runtime:
        return True
    expected = os.environ.get("VESTRY_DESKTOP_STARTUP_TOKEN", "")
    supplied = websocket.cookies.get("vestry_desktop_startup", "")
    return bool(expected and supplied) and hmac.compare_digest(supplied, expected)


async def _authorize_ws(
    websocket: WebSocket,
    *,
    access_token: str | None,
) -> tuple[bool, str]:
    """Authenticate WS after the first subscribe frame.

    The browser cannot set an ``Authorization`` header for WebSocket handshakes.
    The old implementation put bearer tokens in ``Sec-WebSocket-Protocol``,
    which can be logged by proxies. The connection now accepts only the stable
    marker protocol and carries the bearer token in the first JSON frame.
    """

    if not _desktop_startup_token_valid(websocket):
        return False, ""
    authorization = f"Bearer {access_token}" if access_token else None
    session_cookie = websocket.cookies.get(USER_SESSION_COOKIE_NAME)
    try:
        current_user = await get_current_user(
            authorization=authorization,
            session_cookie=session_cookie,
        )
    except HTTPException as exc:
        logger.info(
            "agents_ws_auth_rejected",
            status=exc.status_code,
            detail=str(exc.detail),
        )
        return False, ""
    except Exception as exc:
        logger.warning("agents_ws_auth_error", error=str(exc))
        return False, ""
    return True, current_user.actor


def _ws_event_supported(event: Mapping[str, Any], capabilities: frozenset[str]) -> bool:
    """Return whether a negotiated client can consume one runtime event.

    Work activities are optional presentation state. Older ``vestry.v1``
    clients fail closed on unknown discriminated-union members, so the server
    withholds this event unless the subscribe op explicitly advertises support.
    Accuracy-bearing and terminal events remain mandatory.
    """

    return (
        event.get("event") != "work_activity"
        or _WS_WORK_ACTIVITY_CAPABILITY in capabilities
    )


async def _ws_send_loop(
    websocket: WebSocket,
    subscriber,
    *,
    after_seq: int,
    capabilities: frozenset[str] = frozenset(),
) -> None:
    """Drain the subscriber queue to the socket, dedup by global seq."""
    last_seq = after_seq
    while True:
        message = await subscriber.queue.get()
        if message.get("type") == "event":
            seq = int(message.get("seq", 0))
            if seq <= last_seq:
                continue
            last_seq = seq
            data = message.get("data")
            if isinstance(data, Mapping) and not _ws_event_supported(
                data, capabilities
            ):
                continue
        await websocket.send_json(message)


async def _build_ws_session_state(
    session_id: str,
    *,
    actor: str,
    had_replay_events: bool,
    is_fresh_subscribe: bool,
) -> tuple[dict[str, Any], str]:
    """Build the ``session_state`` sidecar + transcript_source (VES-168 A).

    Returns ``(session_state_message, transcript_source)``. Mutable metadata
    (active tip, feedback, proposals, and post-hoc verification) is sourced from the
    same active-chain history read + hydration the REST ``/history`` endpoint
    uses, so the event-sourced client renders identical mutable answer state.

    ``transcript_source`` is ``"legacy"`` only for a fresh subscribe that found
    no ``chat_run_events`` but does have REST history (a pre-event-sourcing
    session) — the client then falls back to the REST rendering path.
    """
    from vestry.presentation.dependencies.providers import (
        get_session_history_service,
    )

    memory = get_memory_service()
    analysis = AnalysisService(
        get_session_history_service(),
        get_proposal_service(),
    )
    history_rows: list[dict[str, Any]] = []
    try:
        history_rows = await analysis.get_session_history(
            session_id, limit=50, user_id=actor
        )
    except Exception as exc:
        logger.warning(
            "ws_session_state_history_failed",
            session_id=session_id,
            error=str(exc),
        )

    active_tip: str | None = None
    if memory is not None:
        try:
            active_tip = await memory.get_active_tip_interaction_id(
                session_id,
                user_id=actor,
            )
        except Exception:
            active_tip = None

    feedback_votes: dict[str, int] = {}
    interactions: list[dict[str, Any]] = []
    for row in history_rows:
        interaction_id = row.get("id")
        if not isinstance(interaction_id, str) or not interaction_id:
            continue
        vote = row.get("feedback_vote")
        if vote in (1, -1):
            feedback_votes[interaction_id] = int(vote)
        groups = row.get("proposal_groups") or []
        approvals = row.get("approvals") or []
        posthoc_verification = row.get("posthoc_verification")
        if groups or approvals or posthoc_verification is not None:
            interactions.append(
                {
                    "interaction_id": interaction_id,
                    "proposal_groups": groups,
                    "approvals": approvals,
                    "posthoc_verification": posthoc_verification,
                }
            )

    transcript_source = "events"
    if is_fresh_subscribe and not had_replay_events:
        transcript_source = "legacy" if history_rows else "events"

    message = {
        "type": "session_state",
        "session_id": session_id,
        "active_tip_interaction_id": active_tip,
        "feedback_votes": feedback_votes,
        "interactions": interactions,
    }
    return message, transcript_source


@router.websocket("/ws")
async def agents_ws(websocket: WebSocket) -> None:
    """Single WebSocket per client: typed ops in, runtime events out (VES-168).

    Replaces the chat SSE endpoints. The connection subscribes to a resident
    :class:`SessionActor`; reconnection replays from ``after_seq``.
    """
    accepted = _accepted_ws_subprotocol(websocket)
    if _has_legacy_bearer_subprotocol(websocket):
        await websocket.close(code=4401)
        return
    if not _ws_origin_allowed(websocket):
        await websocket.close(code=4403)
        return

    await websocket.accept(subprotocol=accepted)

    actor_handle = None
    subscriber = None
    send_task: asyncio.Task[None] | None = None
    try:
        # First frame must be `subscribe`; it binds the connection to a session.
        first_raw = await websocket.receive_text()
        first_op = CLIENT_OP_ADAPTER.validate_json(first_raw)
        if not isinstance(first_op, SubscribeOp):
            await websocket.send_json(
                {"type": "error", "detail": "First op must be 'subscribe'"}
            )
            await websocket.close(code=4400)
            return
        ok, actor = await _authorize_ws(
            websocket,
            access_token=first_op.access_token,
        )
        if not ok:
            await websocket.send_json({"type": "error", "detail": "Unauthorized"})
            await websocket.close(code=4401)
            return

        manager = get_session_manager()
        if manager is None:
            await websocket.send_json(
                {"type": "error", "detail": "Chat runtime is unavailable"}
            )
            await websocket.close(code=1011)
            return

        actor_handle = await manager.get_or_create(
            first_op.session_id,
            owner_user_id=actor,
        )
        subscriber = actor_handle.attach(actor=actor)
        client_capabilities = frozenset(first_op.capabilities)

        # Replay persisted events ahead of the live tail (ordered, deduped,
        # active-chain filtered). ``replay_max`` advances across negotiated
        # presentation events even when an older client cannot consume them;
        # otherwise reconnecting that client would request the same hidden
        # event forever.
        records = await actor_handle.fetch_replay(
            after_seq=first_op.after_seq, user_id=actor
        )
        replay_max = first_op.after_seq
        for record in records:
            replay_max = max(replay_max, record.global_seq)
            if not _ws_event_supported(record.event, client_capabilities):
                continue
            await websocket.send_json(
                {"type": "event", "seq": record.global_seq, "data": record.event}
            )

        session_state, transcript_source = await _build_ws_session_state(
            first_op.session_id,
            actor=actor,
            had_replay_events=bool(records),
            is_fresh_subscribe=first_op.after_seq == 0,
        )
        await websocket.send_json(
            {
                "type": "replay_complete",
                "seq": replay_max,
                "transcript_source": transcript_source,
            }
        )
        await websocket.send_json(session_state)

        send_task = asyncio.create_task(
            _ws_send_loop(
                websocket,
                subscriber,
                after_seq=replay_max,
                capabilities=client_capabilities,
            ),
            name=f"ws-send-{first_op.session_id}",
        )

        # Read loop: validate + translate ops into actor submissions.
        while True:
            raw = await websocket.receive_text()
            try:
                op = CLIENT_OP_ADAPTER.validate_json(raw)
            except Exception as exc:
                await websocket.send_json(
                    {"type": "error", "detail": f"Invalid op: {exc}"}
                )
                continue
            _submit_ws_op(actor_handle, op, actor=actor)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("agents_ws_failed", error=str(exc))
    finally:
        if send_task is not None and not send_task.done():
            send_task.cancel()
        if actor_handle is not None and subscriber is not None:
            actor_handle.detach(subscriber)


def _submit_ws_op(actor_handle, op, *, actor: str) -> None:
    """Translate a validated WS op model into a session-actor op."""
    from vestry.runtime.session_actor import (
        InterruptOp,
        ProposalDecisionOp,
        ToolPermissionOp,
        UserTurnOp,
    )

    if isinstance(op, UserTurnOpModel):
        run_id = str(uuid.uuid4())
        received_at_ns = time.monotonic_ns()
        from vestry.orchestrator.chat_model_modes import (
            provider_options_for_chat_model_mode,
            resolve_chat_model_mode,
        )

        profile = resolve_chat_model_mode(op.model_profile_id)
        actor_handle.submit(
            UserTurnOp(
                kind="user_turn",
                query=op.query,
                actor=actor,
                user_id=actor,
                provider=profile.provider.value,
                provider_model=profile.provider_model,
                provider_options=provider_options_for_chat_model_mode(profile.id),
                current_route=op.current_route,
                active_ledger_id=op.active_ledger_id,
                enable_web_search=op.enable_web_search,
                mentions=tuple(
                    m.model_dump(mode="json", exclude_none=True) for m in op.mentions
                ),
                expected_active_tip_interaction_id=op.expected_active_tip_interaction_id,
                mode=op.mode,
                interaction_id=op.interaction_id,
                run_id=run_id,
                received_at_ns=received_at_ns,
                runtime_metadata={
                    "model_profile_id": profile.id,
                    "client_turn_id": op.client_turn_id,
                    "client_sent_at_ms": op.client_sent_at_ms,
                },
            )
        )
    elif isinstance(op, LatencyObservationOpModel):
        from vestry.runtime.run_latency import run_latency_registry

        run_latency_registry.observe_elapsed(
            op.run_id,
            op.milestone,
            elapsed_ms=op.elapsed_ms,
            required_attributes={"client_turn_id": op.client_turn_id},
        )
    elif isinstance(op, InterruptOpModel):
        actor_handle.submit(InterruptOp(kind="interrupt", actor=actor))
    elif isinstance(op, ToolPermissionOpModel):
        actor_handle.submit(
            ToolPermissionOp(
                kind="tool_permission",
                call_id=op.call_id,
                approved=op.approved,
                actor=actor,
                user_id=actor,
                answers=op.answers,
            )
        )
    elif isinstance(op, ProposalDecisionOpModel):
        actor_handle.submit(
            ProposalDecisionOp(
                kind=op.op,
                proposal_id=op.proposal_id,
                actor=actor,
            )
        )


# =============================================================================
# Chat endpoints
# =============================================================================
# VES-168 hard cut: the chat runtime moved to the `/agents/ws` WebSocket
# session actor (see above). The legacy SSE endpoints (`/analyze/sse`,
# `/.../edit/sse`, `/.../regenerate/sse`, `/tool-permissions/resolve[/sse]`)
# and the single-proposal `/approve` JSON route were removed. User turns,
# branch edit/regenerate, tool-permission resolution, and proposal
# approve/reject are now typed WS ops. Proposal *group* endpoints below remain
# JSON (multi-item approval surface).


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
    doc = await get_doc(group_id, actor=current_user.actor)  # type: ignore[misc]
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


@router.post(
    "/proposal-groups/{group_id}/items/{item_id}/reject",
    response_model=ProposalGroupResponse,
)
async def reject_proposal_group_item(
    group_id: str,
    item_id: str,
    body: ProposalRejectItemRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    reject_item = getattr(proposal_service, "reject_item", None)
    if not callable(reject_item):
        raise HTTPException(status_code=503, detail="Proposal groups are not available")
    try:
        doc = await reject_item(  # type: ignore[misc]
            group_id,
            item_id,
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
            actor=current_user.actor,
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
    Resolve the provider and provider-native model for Vestry Loop.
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

    _require_tool_playground_admin(current_user)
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

    _require_tool_playground_admin(current_user)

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

    playground_session_id = f"tool-playground:{current_user.actor}"
    if body.attribution_token is None:
        run_id = str(uuid.uuid4())
        attribution_run = AttributionRun.open(
            run_id=run_id,
            session_id=playground_session_id,
        )
    else:
        try:
            raw_snapshot = verify_tool_attribution_token(
                body.attribution_token,
                actor=current_user.actor,
            )
            previous_snapshot = AttributionRunSnapshot.model_validate_json(
                json.dumps(
                    raw_snapshot,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=503,
                detail="Tool attribution signing is unavailable.",
            ) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid attribution snapshot: {exc}",
            ) from exc
        if previous_snapshot.session_id != playground_session_id:
            raise HTTPException(
                status_code=403,
                detail="Attribution snapshot belongs to another playground actor.",
            )
        run_id = previous_snapshot.run_id
        attribution_run = AttributionRun.from_snapshot(previous_snapshot)
    call_id = str(uuid.uuid4())
    runtime_handler = build_runtime_tool_handlers(
        custom_tool_handlers=bind_attributed_answer_handler(
            {tool_def.name: handler},
            attribution_run=attribution_run,
        ),
        attribution_run=attribution_run,
    )[tool_def.name]

    started_at = time.perf_counter()
    try:
        with ledger_owner_scope(current_user.actor):
            output = await runtime_handler(arguments, call_id=call_id)
    except Exception as exc:
        output = {
            "error": True,
            "summary": f"Tool failed: {exc.__class__.__name__}: {exc}",
        }
    duration_ms = int((time.perf_counter() - started_at) * 1000)
    summary = ToolOutcomeAdapter.summary(tool_def.name, output)
    status = _tool_status(output)
    evidence = _tool_materialized_evidence(output)
    projected_output = project_model_output(output, body.projection)
    if isinstance(projected_output, dict):
        projected_output = {
            key: value for key, value in projected_output.items() if key != "evidence"
        }
    try:
        attribution_token = issue_tool_attribution_token(
            actor=current_user.actor,
            snapshot=attribution_run.freeze().model_dump(mode="json"),
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail="Tool attribution signing is unavailable.",
        ) from exc
    return ToolExecuteResponse(
        tool_name=tool_def.name,
        run_id=run_id,
        call_id=call_id,
        status=status,
        duration_ms=duration_ms,
        summary=summary,
        output=projected_output,
        display=build_tool_result_display(
            tool_def,
            tool_name=tool_def.name,
            summary=summary,
            output=projected_output,
            status=status,
        ),
        evidence=evidence,
        attribution_token=attribution_token,
    )


@router.get(
    "/sessions",
    response_model=list[SessionSummary],
)
async def get_sessions(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    limit: int = 100,
    archived: bool = False,
) -> list[SessionSummary]:
    """
    Get active chat history session rows.

    Returns:
        Session rows ordered by most recent activity.
    """
    try:
        if archived:
            rows = await service.get_session_summaries(
                limit=limit,
                user_id=current_user.actor,
                archived=True,
            )
        else:
            rows = await service.get_session_summaries(
                limit=limit,
                user_id=current_user.actor,
            )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "session_history_unavailable",
                "message": "Chat history is temporarily unavailable.",
            },
        ) from exc
    return [SessionSummary.model_validate(row) for row in rows]


@router.put(
    "/sessions/{session_id}/read-state",
    response_model=SessionReadStateResponse,
)
async def update_session_read_state(
    session_id: str,
    body: SessionReadStateUpdate,
    service: Annotated[
        SessionReadStateService | None,
        Depends(get_session_read_state_service),
    ],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SessionReadStateResponse:
    """Advance the authenticated user's cursor through rendered session activity."""
    if service is None:
        raise HTTPException(status_code=503, detail="Session read state unavailable")
    state = await service.mark_read(
        session_id=session_id,
        user_id=current_user.actor,
        through_global_seq=body.through_global_seq,
    )
    if state is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionReadStateResponse(
        session_id=state.session_id,
        last_read_global_seq=state.last_read_global_seq,
        latest_attention_global_seq=state.latest_attention_global_seq,
        is_unread=state.is_unread,
    )


@router.put(
    "/sessions/{session_id}/organization",
    response_model=SessionOrganizationResponse,
)
async def update_session_organization(
    session_id: str,
    body: SessionOrganizationUpdate,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SessionOrganizationResponse:
    """Update pinned/archive state for an owner-scoped chat session."""
    state = await service.update_session_organization(
        session_id,
        user_id=current_user.actor,
        is_pinned=body.is_pinned,
        is_archived=body.is_archived,
    )
    if state is None:
        raise HTTPException(status_code=404, detail="Session not found")
    archived_at = state.get("archived_at")
    return SessionOrganizationResponse(
        session_id=str(state["session_id"]),
        is_pinned=bool(state["is_pinned"]),
        is_archived=archived_at is not None,
        archived_at=archived_at,
    )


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
    titles, statuses = await service.get_session_title_lookup(
        body.session_ids,
        user_id=current_user.actor,
    )
    return SessionTitleLookupResponse(titles=titles, statuses=statuses)


@router.get(
    "/runs/{run_id}/accounting-barrier",
    response_model=RunAccountingBarrierResponse,
)
async def get_run_accounting_barrier(
    run_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> RunAccountingBarrierResponse:
    """Return payload-free post-terminal accounting for this owner's run."""

    if memory_service is None:
        raise HTTPException(status_code=503, detail="Memory service unavailable")
    store = accounting_barrier_store_for(memory_service)
    try:
        snapshot = await store.get(user_id=current_user.actor, run_id=run_id)
    except (AccountingBarrierNotFound, ValueError) as exc:
        # The same response covers an absent barrier and another owner's run.
        raise HTTPException(
            status_code=404,
            detail="Run accounting barrier not found",
        ) from exc
    return RunAccountingBarrierResponse(
        contract_version=ACCOUNTING_BARRIER_CONTRACT_VERSION,
        contract_fingerprint=ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT,
        run_id=snapshot.run_id,
        session_id=snapshot.session_id,
        terminal_event=snapshot.terminal_event,
        sealed=snapshot.sealed,
        quiescent=snapshot.quiescent,
        expected_jobs=snapshot.expected_jobs,
        registered_jobs=snapshot.registered_jobs,
        terminal_jobs=snapshot.terminal_jobs,
        failed_jobs=snapshot.failed_jobs,
        cancelled_jobs=snapshot.cancelled_jobs,
        manifest_fingerprint=snapshot.manifest_fingerprint,
        job_kind_summaries={
            kind: AccountingJobKindSummaryResponse(
                expected_jobs=summary.expected_jobs,
                registered_jobs=summary.registered_jobs,
                terminal_jobs=summary.terminal_jobs,
                failed_jobs=summary.failed_jobs,
                cancelled_jobs=summary.cancelled_jobs,
            )
            for kind, summary in snapshot.job_kind_summaries.items()
        },
        updated_at=snapshot.updated_at,
    )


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
    await service.set_session_title(
        session_id,
        body.title.strip(),
        user_id=current_user.actor,
    )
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
    try:
        return await service.get_session_history(
            session_id=session_id,
            limit=limit,
            user_id=current_user.actor,
        )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "session_history_unavailable",
                "message": "Chat history is temporarily unavailable.",
            },
        ) from exc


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
                await rag_store.upsert_validated_success_case(
                    interaction,
                    user_id=current_user.actor,
                )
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


@router.get(
    "/sessions/{session_id}/interactions/{interaction_id}/posthoc-verification",
    response_model=PostHocVerificationRecord,
)
async def get_interaction_posthoc_verification(
    session_id: str,
    interaction_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> PostHocVerificationRecord:
    """Return the newest deterministic verification for the persisted snapshot."""

    if memory_service is None:
        raise HTTPException(status_code=503, detail="Memory service unavailable")
    record = await memory_service.get_posthoc_verification(
        session_id=session_id,
        interaction_id=interaction_id,
        user_id=current_user.actor,
        algorithm_version=POSTHOC_ALGORITHM_VERSION,
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Post-hoc verification not found")
    return record


@router.post(
    "/sessions/{session_id}/interactions/{interaction_id}/posthoc-verification",
    response_model=PostHocVerificationRecord,
)
async def verify_interaction_snapshot(
    session_id: str,
    interaction_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> PostHocVerificationRecord:
    """Recalculate every cited number from the immutable generation snapshot."""

    if memory_service is None:
        raise HTTPException(status_code=503, detail="Memory service unavailable")
    try:
        return await PostHocVerificationService(memory_service).verify(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=current_user.actor,
        )
    except PostHocInteractionNotFound as exc:
        raise HTTPException(status_code=404, detail="Interaction not found") from exc
    except PostHocAnswerNotAttributed as exc:
        raise HTTPException(
            status_code=409,
            detail="Interaction has no attributed answer snapshot",
        ) from exc


# =============================================================================
# Runtime skills (catalog + preferences)
# =============================================================================


@router.get(
    "/skills/catalog",
    response_model=SkillCatalogResponse,
)
async def get_skills_catalog(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SkillCatalogResponse:
    """List built-in skills with effective enablement for this actor."""
    _ = current_user
    registry = get_skill_registry()
    items: list[SkillCatalogItem] = []
    for manifest in user_visible_skill_manifests(registry):
        items.append(
            SkillCatalogItem(
                id=manifest.id,
                display_name=manifest.display_name,
                description=manifest.description,
                when_to_use=manifest.when_to_use,
                body_markdown=registry.load_preview_markdown(manifest.id) or "",
                source_files=list(registry.list_source_files(manifest.id)),
                allowed_tools=list(manifest.allowed_tools),
                enabled_by_default=True,
                user_enabled=True,
            )
        )
    return SkillCatalogResponse(items=items)


@router.get(
    "/skills/{skill_id}/source-files/{file_name:path}",
    response_model=SkillSourceFileResponse,
)
async def get_skill_source_file(
    skill_id: str,
    file_name: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SkillSourceFileResponse:
    """Return a real same-directory markdown source file for a built-in skill."""
    _ = current_user
    registry = get_skill_registry()
    markdown = registry.load_source_file_markdown(skill_id, file_name)
    if markdown is None:
        raise HTTPException(status_code=404, detail="Skill source file not found.")
    return SkillSourceFileResponse(
        skill_id=skill_id,
        file_name=file_name,
        markdown=markdown,
    )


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
    await save_user_skill_preferences(
        memory_service,
        actor=current_user.actor,
        prefs=prefs,
    )
    return UserSkillPreferencesResponse(
        disabled_ids=sorted(prefs.disabled_ids),
        version=prefs.version,
    )


def _model_preferences_response(
    prefs: UserModelPreferences,
) -> ModelPreferencesResponse:
    slots: list[ModelSlotStateSchema] = []
    allowed: set[str] = set()
    for binding in resolve_all(prefs=prefs):
        definition = get_slot_definition(binding.slot)
        if not definition.user_configurable:
            continue
        allowed.update(definition.allowed_keys)
        override = prefs.override_for(binding.slot) if prefs else None
        slots.append(
            ModelSlotStateSchema(
                slot=binding.slot.value,
                group=definition.group,
                title=definition.title,
                description=definition.description,
                provider=binding.provider,
                model=binding.model,
                label=binding.label,
                enabled=binding.enabled,
                has_enable_flag=definition.has_enable_flag,
                allowed_keys=sorted(definition.allowed_keys),
                source=binding.source,
                mode=override.mode if override is not None else None,
            )
        )
    options = [
        ModelOptionSchema(
            provider=option.provider,
            model=option.model,
            label=option.label,
            key=option.key,
        )
        for option in MODEL_OPTIONS
        if option.key in allowed
    ]
    return ModelPreferencesResponse(
        version=prefs.version,
        options=options,
        slots=slots,
    )


@router.get(
    "/model-preferences",
    response_model=ModelPreferencesResponse,
)
async def get_model_preferences(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> ModelPreferencesResponse:
    prefs = await load_user_model_preferences(memory_service, actor=current_user.actor)
    return _model_preferences_response(prefs)


@router.put(
    "/model-preferences",
    response_model=ModelPreferencesResponse,
)
async def put_model_preferences(
    body: ModelPreferencesUpdate,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[MemoryService | None, Depends(get_memory_service)],
) -> ModelPreferencesResponse:
    if memory_service is None:
        raise HTTPException(
            status_code=503,
            detail="Memory service is unavailable; cannot persist model preferences.",
        )

    overrides: dict[ModelSlot, SlotOverride] = {}
    for entry in body.slots:
        try:
            slot = ModelSlot(entry.slot)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail=f"Unknown model slot: {entry.slot}"
            ) from exc
        # Chat turn model lives in ChatInput — never accept settings overrides.
        if slot is ModelSlot.CHAT_DEFAULT:
            continue
        try:
            definition = get_slot_definition(slot)
        except KeyError as exc:
            raise HTTPException(
                status_code=400, detail=f"Unknown model slot: {entry.slot}"
            ) from exc
        if not definition.user_configurable:
            continue
        key = f"{entry.provider}:{entry.model}"
        if key not in definition.allowed_keys:
            raise HTTPException(
                status_code=400,
                detail=f"Model {key} is not allowed for slot {slot.value}",
            )
        enabled = entry.enabled if definition.has_enable_flag else None
        mode = (
            entry.mode.strip()
            if isinstance(entry.mode, str) and entry.mode.strip()
            else None
        )
        if mode is not None:
            from vestry.orchestrator.chat_model_modes import (
                chat_model_mode_ids,
                resolve_chat_model_mode,
            )

            if mode not in chat_model_mode_ids():
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown model mode: {mode}",
                )
            profile = resolve_chat_model_mode(mode)
            if (
                profile.provider.value != entry.provider
                or profile.provider_model != entry.model
            ):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Mode {mode} does not belong to {entry.provider}:{entry.model}"
                    ),
                )
        overrides[slot] = SlotOverride(
            provider=entry.provider,
            model=entry.model,
            enabled=enabled,
            mode=mode,
        )

    prefs = UserModelPreferences(overrides=overrides, version=1)
    await save_user_model_preferences(
        memory_service,
        actor=current_user.actor,
        prefs=prefs,
    )
    return _model_preferences_response(prefs)
