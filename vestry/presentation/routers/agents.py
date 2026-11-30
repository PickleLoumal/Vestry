"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

Chat runtime:
- /ws: WebSocket session-actor transport (VES-168). User turns, thread forks,
  and tool-permission resolution are typed WS requests; legacy
  SSE/JSON chat endpoints were removed in the hard cut. Proposal-group
  decisions use the versioned REST resources below.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, Any, BinaryIO, Literal
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    WebSocketException,
)
from fastapi.responses import JSONResponse, StreamingResponse

from vestry.analysis_runtime import (
    AnalysisWorkspaceError,
    AnalysisWorkspaceResourceLimitError,
    AnalysisWorkspaceService,
    ProcessError,
    analysis_session_scope_id,
)
from vestry.application.services.analysis import AnalysisService
from vestry.application.services.posthoc_verification import (
    PostHocAnswerNotAttributed,
    PostHocInteractionNotFound,
    PostHocVerificationService,
)
from vestry.application.services.proposal_models import (
    ProposalApprovalPreferences,
    ProposalApprovalPreferenceUpdate,
    document_to_proposal_group_api,
)
from vestry.application.services.proposals import (
    ProposalService,
    ProposalVersionConflictError,
)
from vestry.application.services.session_history import SessionHistoryUnavailable
from vestry.application.services.session_read_state import SessionReadStateStore
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.posthoc_verification import (
    POSTHOC_ALGORITHM_VERSION,
    PostHocVerificationRecord,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import (
    ToolResultProofPersistenceResult,
    ToolResultProofRef,
    ToolResultSnapshot,
    persist_tool_result_snapshot_with_retry,
)
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.config import settings
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.subscription import StaleSubscriptionVersionError
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_display import build_tool_result_display
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    validate_tool_arguments,
)
from vestry.orchestrator.tool_outcome import ToolOutcome, ToolRuntimeFatalError
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    is_tool_admitted,
)
from vestry.orchestrator.tool_result_store import (
    project_model_output,
    project_tool_model_output,
)
from vestry.orchestrator.tool_runtime_handlers import (
    ToolResultProofTaskRegistry,
    build_runtime_tool_handlers,
)
from vestry.presentation.dependencies import (
    CurrentUser,
    get_analysis_service,
    get_analysis_workspace_service,
    get_current_user,
    get_market_data_engine,
    get_model_preferences_repository,
    get_proposal_service,
    get_runtime_store,
    get_session_manager,
    get_session_read_state_store,
    get_tool_definition_registry,
)
from vestry.presentation.dependencies.auth import (
    issue_tool_attribution_token,
    verify_tool_attribution_token,
)
from vestry.presentation.dependencies.providers import prepare_execution_runtime
from vestry.presentation.schemas.agents import (
    AccountingJobKindSummaryResponse,
    EvidenceResolveRequest,
    EvidenceResolveResponse,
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
    ToolProofStatus,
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
)
from vestry.presentation.schemas.ws import (
    CLIENT_MESSAGE_ADAPTER,
    ChatAttachmentReferenceModel,
    ClientRequest,
    LatencyObservationRequestModel,
    SubscribeRequestModel,
    ThreadForkRequestModel,
    ThreadRevertRequestModel,
    ThreadTurnsListRequestModel,
    ToolPermissionRequestModel,
    TurnInterruptRequestModel,
    TurnStartRequestModel,
    TurnSteerRequestModel,
)
from vestry.presentation.websocket_auth import (
    WS_HANDSHAKE_TIMEOUT_SECONDS,
    desktop_startup_token_valid,
    ws_dependency_unavailable,
)
from vestry.presentation.websocket_auth import (
    accepted_ws_subprotocol as _accepted_ws_subprotocol,
)
from vestry.presentation.websocket_auth import (
    authorize_ws as _authorize_ws,
)
from vestry.presentation.websocket_auth import (
    has_bearer_subprotocol as _has_bearer_subprotocol,
)
from vestry.presentation.websocket_auth import (
    ws_origin_allowed as _ws_origin_allowed,
)
from vestry.runtime.accounting_barrier import (
    ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT,
    ACCOUNTING_BARRIER_CONTRACT_VERSION,
    AccountingBarrierNotFound,
    accounting_barrier_store_for,
)
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.model_routing import (
    MODEL_OPTIONS,
    ModelPreferencesRepository,
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    get_slot_definition,
    load_user_model_preferences,
    resolve_all,
    save_user_model_preferences,
)
from vestry.runtime.skills.registry import get_skill_registry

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
        "openai": settings.openai_model,
        "chatgpt": settings.openai_model,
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


@dataclass(frozen=True, slots=True)
class _ToolPlaygroundAdmission:
    is_read_only: bool
    is_destructive: bool
    disabled_reason: str | None


def _tool_playground_admission(tool_def: ToolDef) -> _ToolPlaygroundAdmission:
    """Apply canonical runtime admission plus Playground-specific safety gates."""

    is_read_only = tool_def.is_read_only
    try:
        destructive_predicate = tool_def.semantics.is_destructive
        is_destructive = (
            bool(destructive_predicate(_TOOL_PLAYGROUND_REQUEST))
            if destructive_predicate is not None
            else False
        )
    except Exception:
        return _ToolPlaygroundAdmission(
            is_read_only=is_read_only,
            is_destructive=False,
            disabled_reason="Destructive capability could not be evaluated.",
        )

    if tool_def.catalog.readiness != "ready":
        return _ToolPlaygroundAdmission(
            is_read_only=is_read_only,
            is_destructive=is_destructive,
            disabled_reason=(f"Capability is currently {tool_def.catalog.readiness}."),
        )
    try:
        admitted = is_tool_admitted(tool_def, _TOOL_PLAYGROUND_REQUEST)
    except Exception:
        return _ToolPlaygroundAdmission(
            is_read_only=is_read_only,
            is_destructive=is_destructive,
            disabled_reason="Capability admission could not be evaluated.",
        )
    if not admitted:
        return _ToolPlaygroundAdmission(
            is_read_only=is_read_only,
            is_destructive=is_destructive,
            disabled_reason="Capability is not admitted for manual execution.",
        )

    disabled_reason: str | None = None
    if tool_def.is_native:
        disabled_reason = "Provider-native tools must run inside the model runtime."
    elif tool_def.custom_handler is None:
        disabled_reason = "No local handler is registered for direct execution."
    elif tool_def.name == "tool_result_fetch":
        disabled_reason = "Requires a live runtime session result reference."
    elif not is_read_only:
        disabled_reason = "This tool can write or mutate application state."
    elif is_destructive:
        disabled_reason = "This tool is marked destructive."
    elif tool_def.semantics.requires_user_interaction:
        disabled_reason = "This tool requires an interactive chat resume flow."
    elif tool_def.display.interaction_kind in {"permission", "proposal", "question"}:
        disabled_reason = "Approval/proposal tools must run through the proposal UI."
    return _ToolPlaygroundAdmission(
        is_read_only=is_read_only,
        is_destructive=is_destructive,
        disabled_reason=disabled_reason,
    )


def _tool_materialized_evidence(
    outcome: ToolOutcome,
) -> list[MaterializedToolEvidence]:
    materialized: list[MaterializedToolEvidence] = []
    for item in outcome.evidence() or []:
        materialized.append(
            MaterializedToolEvidence.model_validate_json(
                json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            )
        )
    return materialized


def _tool_result_metadata(tool_def: ToolDef) -> ToolResultMetadata:
    output_schema = thaw_json_value(tool_def.results.output_schema)
    return ToolResultMetadata(
        output_schema=output_schema if isinstance(output_schema, dict) else None,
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
    admission = _tool_playground_admission(tool_def)
    capability_kind = tool_def.display.capability_kind
    if capability_kind is None:
        raise ValueError(f"tool {tool_def.name!r} is missing capability metadata")
    return ToolCatalogItem(
        name=tool_def.name,
        aliases=list(tool_def.semantics.aliases),
        description=tool_def.render_description(_TOOL_PLAYGROUND_REQUEST),
        input_schema=thaw_json_value(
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
        is_read_only=admission.is_read_only,
        is_destructive=admission.is_destructive,
        requires_user_interaction=tool_def.semantics.requires_user_interaction,
        tool_ref=tool_def.tool_ref,
        namespace=tool_def.catalog.namespace,
        contract_version=tool_def.catalog.contract_version,
        schema_digest=tool_def.schema_digest,
        exposure=tool_def.catalog.exposure,
        readiness=tool_def.catalog.readiness,
        is_executable=admission.disabled_reason is None,
        disabled_reason=admission.disabled_reason,
        result_metadata=_tool_result_metadata(tool_def),
    )


# =============================================================================
# WebSocket session actor endpoint (VES-168)
# =============================================================================


def _desktop_startup_token_valid(websocket: WebSocket) -> bool:
    """Validate the shared browser WebSocket startup-token contract."""

    return desktop_startup_token_valid(websocket)


def _ws_request_id(raw: str) -> str | int | None:
    """Recover the Codex request id before typed request deserialization."""

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    request_id = payload.get("id")
    if isinstance(request_id, bool) or not isinstance(request_id, (str, int)):
        return None
    return request_id


async def _ws_send_loop(
    websocket: WebSocket,
    subscriber,
    *,
    after_seq: int,
    history_revision: int = 0,
) -> None:
    """Stream the live tail until a revert invalidates this replay cursor."""
    last_seq = after_seq
    while True:
        message = await subscriber.queue.get()
        if message.get("method") == "thread/reverted":
            if message["params"]["sequence"] > history_revision:
                return
            continue
        message_type = message.get("type")
        if message_type == "protocol_record":
            seq = int(message.get("seq", 0))
            if seq <= last_seq:
                continue
            last_seq = seq
            await websocket.send_json(message.get("data"))
            continue
        await websocket.send_json(message)


async def _ws_response_send_loop(websocket: WebSocket, subscriber) -> None:
    """RPC correlation is independent of historical transcript publication."""
    while True:
        await websocket.send_json(await subscriber.responses.get())


async def _build_ws_session_state(
    session_id: str,
    *,
    analysis_service: AnalysisService,
    actor: str,
    active_tip_turn_id: str | None,
    active_turn_id: str | None,
    visible_turn_ids: tuple[str, ...],
) -> dict[str, Any]:
    """Build the mutable ``session_state`` sidecar (VES-168 A).

    Active tip, feedback, proposals, and post-hoc verification are hydrated
    beside the one canonical event transcript. Legacy history is materialized
    once by migration and never selected at runtime.
    """
    history_rows = await analysis_service.get_turn_sidecars(
        list(visible_turn_ids),
        user_id=actor,
    )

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
        posthoc_verification = row.get("posthoc_verification")
        if groups or posthoc_verification is not None:
            interactions.append(
                {
                    "interaction_id": interaction_id,
                    "proposal_groups": groups,
                    "posthoc_verification": posthoc_verification,
                }
            )

    return {
        "sessionId": session_id,
        "activeTipTurnId": active_tip_turn_id,
        "activeTurnId": active_turn_id,
        "feedbackVotes": feedback_votes,
        "interactions": interactions,
    }


async def _bootstrap_ws_send_loop(
    websocket: WebSocket,
    actor_handle,
    subscriber,
    *,
    session_id: str,
    analysis_service: AnalysisService,
    actor: str,
    after_seq: int,
    subscribe_request_id: str | int,
    ready: asyncio.Event,
) -> None:
    """Materialize replay while the receive loop admits critical turn control."""

    request_id: str | int | None = subscribe_request_id
    while True:
        try:
            replay = await _send_ws_replay(
                websocket,
                actor_handle,
                session_id=session_id,
                actor=actor,
                analysis_service=analysis_service,
                after_seq=after_seq,
                subscribe_request_id=request_id,
            )
        finally:
            ready.set()
        if replay is None:
            return
        through, history_revision = replay
        await _ws_send_loop(
            websocket, subscriber, after_seq=through, history_revision=history_revision
        )
        request_id = None
        after_seq = 0


async def _send_ws_replay(
    websocket: WebSocket,
    actor_handle,
    *,
    session_id: str,
    analysis_service: AnalysisService,
    actor: str,
    after_seq: int,
    subscribe_request_id: str | int | None,
) -> tuple[int, int] | None:
    stage = "replay_snapshot"
    record = None
    try:
        from vestry.runtime.chat_protocol import protocol_record_notification

        snapshot = await actor_handle.replay_snapshot(
            user_id=actor,
            limit=25,
        )
        if after_seq < snapshot.last_revert_sequence:
            # This subscriber missed a replacement of the visible history. Its
            # cached prefix cannot be extended by applying deltas to the old tail.
            await websocket.send_json(
                {
                    "method": "thread/reverted",
                    "params": {
                        "threadId": session_id,
                        "sequence": snapshot.last_revert_sequence,
                    },
                }
            )
            after_seq = 0
        replay_max = max(after_seq, snapshot.through_sequence)
        replay_turn_ids: dict[str, None] = {}
        stage = "read_history"
        async for page in actor_handle.fetch_replay_pages(
            after_seq=after_seq,
            user_id=actor,
            through_sequence=snapshot.through_sequence,
            turn_ids=snapshot.visible_turn_ids if after_seq == 0 else None,
        ):
            for record in page:
                replay_turn_ids[record.turn_id] = None
                stage = "project_record"
                notification = protocol_record_notification(record)
                if notification is not None:
                    stage = "send_notification"
                    await websocket.send_json(notification)
                    replay_max = max(replay_max, record.sequence)
                stage = "read_history"
            # Even an immediately writable local socket must not monopolize
            # the actor loop while a cold transcript is being sent.
            await asyncio.sleep(0)
        visible_turn_ids = snapshot.visible_turn_ids
        stage = "hydrate_sidecars"
        session_state = await _build_ws_session_state(
            session_id,
            analysis_service=analysis_service,
            actor=actor,
            active_tip_turn_id=visible_turn_ids[-1] if visible_turn_ids else None,
            active_turn_id=snapshot.active_turn_id,
            visible_turn_ids=tuple(
                dict.fromkeys((*replay_turn_ids, *visible_turn_ids))
            ),
        )

        # Live records remain buffered in the subscriber throughout replay.
        # History and lifecycle belong to the same canonical publication H.
        # Raw admission/terminal ownership can be ahead of its projection, so
        # it must not settle this replay prefix. Drain only records above H.
        stage = "publish_replay"
        await websocket.send_json(
            {"method": "vestry/session/state", "params": session_state}
        )
        replay_params: dict[str, Any] = {"seq": replay_max}
        if after_seq == 0:
            replay_params.update(
                beforeSequence=snapshot.before_sequence,
                hasMore=snapshot.has_more,
            )
        await websocket.send_json(
            {"method": "vestry/replay/completed", "params": replay_params}
        )
        # The client commits durable replay before applying these unsequenced
        # active item snapshots; queued live deltas deduplicate by item offset.
        for notification in actor_handle.transient_notifications():
            await websocket.send_json(notification)
        if subscribe_request_id is not None:
            await websocket.send_json({"id": subscribe_request_id, "result": {}})
        from vestry.infrastructure.sentry_event_policy import recovered

        recovered("ws_session_bootstrap_failed", session_id)
        return replay_max, snapshot.last_revert_sequence
    except (asyncio.CancelledError, WebSocketDisconnect):
        raise
    except Exception as exc:
        from vestry.infrastructure.failure_diagnostics import annotate_failure

        if stage == "project_record":
            annotate_failure(
                exc,
                operation="chat.protocol.project",
                identity={
                    "table": "chat_protocol_records",
                    "session_id": session_id,
                    "run_id": record.turn_id,
                    "record_seq": record.sequence,
                    "record_kind": record.record_kind,
                    "user_id": actor,
                    "request_id": subscribe_request_id,
                },
            )
        await _reject_ws_subscription(
            websocket,
            subscribe_request_id,
            exc,
            session_id=session_id,
            stage=stage,
            user_id=actor,
            after_seq=after_seq,
            record_seq=(
                record.sequence
                if record is not None
                and stage in {"project_record", "send_notification"}
                else None
            ),
        )
        return None


async def _reject_ws_subscription(
    websocket: WebSocket,
    request_id: str | int | None,
    exc: BaseException,
    *,
    session_id: str,
    stage: str,
    **details: Any,
) -> None:
    from vestry.runtime.chat_turn_control import ChatTurnControlError
    from vestry.runtime.session_actor import (
        SessionActorClosedError,
        SessionManagerClosedError,
    )

    retryable = (
        ws_dependency_unavailable(exc)
        or isinstance(exc, (SessionActorClosedError, SessionManagerClosedError))
        or (isinstance(exc, ChatTurnControlError) and exc.code == "ACCOUNT_RESETTING")
    )
    # A transient rejection only becomes actionable when the client gives up.
    log = logger.info if retryable else logger.error
    log(
        "ws_session_bootstrap_failed",
        session_id=session_id,
        request_id=request_id,
        method="vestry/subscribe",
        stage=stage,
        error=str(exc),
        exc_info=exc,
        **details,
    )
    if request_id is not None:
        await websocket.send_json(
            {
                "id": request_id,
                "error": {
                    "code": -32603,
                    "message": "Chat session bootstrap failed",
                    "data": {
                        "code": "CHAT_BOOTSTRAP_FAILED",
                        "retryable": retryable,
                        "stage": stage,
                        "failure_type": type(exc).__name__,
                    },
                },
            }
        )
    await websocket.close(code=1011 if retryable else 4400)


class _WebSocketWriter:
    """Serialize the independent replay and RPC lanes through Starlette's API."""

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket
        self.lock = asyncio.Lock()
        self.closed = False

    async def send_json(self, message) -> None:
        async with self.lock:
            if self.closed:
                raise WebSocketDisconnect(code=1000)
            await self.websocket.send_json(message)

    async def close(self, *, code: int) -> None:
        async with self.lock:
            self.closed = True
            await self.websocket.close(code=code)


class _WsConnectionEnded(Exception):
    """A connection-owned lane finished and ends its sibling tasks."""


_WS_REQUEST_QUEUE_MAXSIZE = 32


async def _run_ws_connection(
    websocket: WebSocket,
    actor_handle,
    subscriber,
    *,
    first_request: SubscribeRequestModel,
    actor: str,
    analysis_service: AnalysisService,
    workspace_service: AnalysisWorkspaceService,
    bootstrap_ready: asyncio.Event,
) -> None:
    from vestry.runtime.session_actor import SessionSubscriberClosed

    writer = _WebSocketWriter(websocket)
    params = first_request.params
    mutations: asyncio.Queue[ClientRequest] = asyncio.Queue(
        maxsize=_WS_REQUEST_QUEUE_MAXSIZE
    )
    history_reads: asyncio.Queue[ClientRequest] = asyncio.Queue(
        maxsize=_WS_REQUEST_QUEUE_MAXSIZE
    )
    interrupts: asyncio.Queue[ClientRequest] = asyncio.Queue(
        maxsize=_WS_REQUEST_QUEUE_MAXSIZE
    )

    async def notifications() -> None:
        await _bootstrap_ws_send_loop(
            writer,
            actor_handle,
            subscriber,
            session_id=params.session_id,
            analysis_service=analysis_service,
            actor=actor,
            after_seq=params.after_seq,
            subscribe_request_id=first_request.id,
            ready=bootstrap_ready,
        )
        # Bootstrap failures already send their correlated error and close.
        raise _WsConnectionEnded()

    async def subscriber_closed() -> None:
        await subscriber.closed.wait()
        raise SessionSubscriberClosed("Chat delivery subscription ended")

    async def process_requests(
        queue: asyncio.Queue[ClientRequest], *, wait_for_replay: bool
    ) -> None:
        if wait_for_replay:
            await bootstrap_ready.wait()
            if send_task.done():
                # Failure releases readiness for cleanup, not admission.
                send_task.result()
                raise _WsConnectionEnded()
        while True:
            request = await queue.get()
            await _process_ws_request(
                actor_handle,
                subscriber,
                request,
                actor=actor,
                thread_id=params.session_id,
                workspace_service=workspace_service,
                analysis_service=analysis_service,
            )

    try:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(
                _ws_response_send_loop(writer, subscriber),
                name=f"ws-responses-{params.session_id}",
            )
            send_task = tasks.create_task(
                notifications(), name=f"ws-send-{params.session_id}"
            )
            tasks.create_task(subscriber_closed(), name="ws-subscription-lifetime")
            for name, queue, wait_for_replay in (
                ("mutations", mutations, True),
                ("history", history_reads, True),
                ("interrupts", interrupts, False),
            ):
                tasks.create_task(
                    process_requests(queue, wait_for_replay=wait_for_replay),
                    name=f"ws-{name}-{params.session_id}",
                )
            # Receive never waits for replay, admission or a history query.
            # Fixed workers preserve mutation order and keep Stop reachable.
            while True:
                raw = await websocket.receive_text()
                try:
                    request = CLIENT_MESSAGE_ADAPTER.validate_json(raw)
                except Exception as exc:
                    request_id = _ws_request_id(raw)
                    if request_id is None:
                        await writer.close(code=4400)
                        raise _WsConnectionEnded() from exc
                    subscriber.put(
                        {
                            "id": request_id,
                            "error": {
                                "code": -32600,
                                "message": f"Invalid request: {exc}",
                            },
                        }
                    )
                    continue
                if isinstance(request, SubscribeRequestModel):
                    subscriber.put(
                        {
                            "id": request.id,
                            "error": {
                                "code": -32600,
                                "message": "Connection is already subscribed",
                            },
                        }
                    )
                    continue
                if _ws_request_may_bypass_replay(request):
                    queue = interrupts
                elif isinstance(request, ThreadTurnsListRequestModel):
                    queue = history_reads
                else:
                    queue = mutations
                try:
                    queue.put_nowait(request)
                except asyncio.QueueFull:
                    _enqueue_ws_request_error(
                        subscriber,
                        request,
                        _WsRequestError(
                            code=-32001,
                            message=(
                                "Chat request queue is full; request was not admitted"
                            ),
                            data={
                                "code": "CHAT_REQUEST_QUEUE_FULL",
                                "capacity": queue.maxsize,
                            },
                        ),
                        session_id=params.session_id,
                    )
    except* (WebSocketDisconnect, _WsConnectionEnded):
        pass
    except* SessionSubscriberClosed:
        with suppress(WebSocketDisconnect, RuntimeError):
            await writer.close(code=subscriber.close_code)


@router.websocket("/ws")
async def agents_ws(
    websocket: WebSocket,
    analysis_service: Annotated[AnalysisService, Depends(get_analysis_service)],
    workspace_service: Annotated[
        AnalysisWorkspaceService,
        Depends(get_analysis_workspace_service),
    ],
) -> None:
    """Single WebSocket per client: Codex RPC in, notifications out.

    Replaces the chat SSE endpoints. The connection subscribes to a resident
    :class:`SessionActor`; reconnection replays from ``after_seq``.
    """
    accepted = _accepted_ws_subprotocol(websocket)
    if _has_bearer_subprotocol(websocket):
        await websocket.close(code=4401)
        return
    if not _ws_origin_allowed(websocket):
        await websocket.close(code=4403)
        return

    await websocket.accept(subprotocol=accepted)

    actor_handle = None
    subscriber = None
    bootstrap_ready = asyncio.Event()
    first_request = None
    bootstrap_stage = "authorize"
    try:
        # The first request binds this resident socket to one session.
        try:
            async with asyncio.timeout(WS_HANDSHAKE_TIMEOUT_SECONDS):
                first_raw = await websocket.receive_text()
        except TimeoutError:
            await websocket.close(code=1008)
            return
        try:
            first_request = CLIENT_MESSAGE_ADAPTER.validate_json(first_raw)
        except Exception as exc:
            request_id = _ws_request_id(first_raw)
            if request_id is not None:
                await websocket.send_json(
                    {
                        "id": request_id,
                        "error": {
                            "code": -32600,
                            "message": f"Invalid request: {exc}",
                        },
                    }
                )
            await websocket.close(code=4400)
            return
        if not isinstance(first_request, SubscribeRequestModel):
            await websocket.send_json(
                {
                    "id": first_request.id,
                    "error": {
                        "code": -32600,
                        "message": "First request must be vestry/subscribe",
                    },
                }
            )
            await websocket.close(code=4400)
            return
        first_params = first_request.params
        ok, actor = await _authorize_ws(
            websocket,
            access_token=first_params.access_token,
        )
        if not ok:
            await websocket.send_json(
                {
                    "id": first_request.id,
                    "error": {
                        "code": -32600,
                        "message": "Unauthorized",
                        "data": {"code": "CHAT_AUTH_REQUIRED"},
                    },
                }
            )
            await websocket.close(code=4401)
            return

        bootstrap_stage = "attach_session"
        manager = get_session_manager()
        if manager is None:
            raise ConnectionError("Chat runtime is unavailable")

        async with asyncio.timeout(WS_HANDSHAKE_TIMEOUT_SECONDS):
            actor_handle = await manager.get_or_create(
                first_params.session_id,
                owner_user_id=actor,
            )
        subscriber = actor_handle.attach(actor=actor)
        # Attach before materializing the snapshot so no live event can fall
        # through the replay/subscription boundary. Mutating requests wait for
        # that boundary below; interrupt alone may bypass it.
        await _run_ws_connection(
            websocket,
            actor_handle,
            subscriber,
            first_request=first_request,
            actor=actor,
            analysis_service=analysis_service,
            workspace_service=workspace_service,
            bootstrap_ready=bootstrap_ready,
        )
    except WebSocketException:
        # FastAPI closes the accepted socket with the authentication failure code.
        raise
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        if isinstance(first_request, SubscribeRequestModel) and subscriber is None:
            with suppress(WebSocketDisconnect):
                await _reject_ws_subscription(
                    websocket,
                    first_request.id,
                    exc,
                    session_id=first_request.params.session_id,
                    stage=bootstrap_stage,
                )
        else:
            logger.error("agents_ws_failed", error=repr(exc), exc_info=exc)
            if subscriber is not None:
                with suppress(WebSocketDisconnect, RuntimeError):
                    await websocket.close(code=1011)
    finally:
        if actor_handle is not None and subscriber is not None:
            actor_handle.detach(subscriber)


def _ws_request_may_bypass_replay(request: Any) -> bool:
    """Only stopping an existing turn may cross the resume boundary."""

    return isinstance(request, TurnInterruptRequestModel)


async def _process_ws_request(
    actor_handle,
    subscriber,
    request,
    *,
    actor: str,
    thread_id: str,
    workspace_service: AnalysisWorkspaceService,
    analysis_service: AnalysisService | None = None,
) -> None:
    """Admit one request while preserving per-connection wire ordering."""

    interrupt_turn_id: str | None = None
    if isinstance(request, TurnInterruptRequestModel):
        interrupt_turn_id = request.params.turn_id
        subscriber.register_interrupt(interrupt_turn_id, request.id)

    try:
        if isinstance(
            request,
            (TurnStartRequestModel, TurnSteerRequestModel, ToolPermissionRequestModel),
        ):
            await prepare_execution_runtime()
        execution = await _execute_ws_request(
            actor_handle,
            request,
            actor=actor,
            thread_id=thread_id,
            workspace_service=workspace_service,
            analysis_service=analysis_service,
        )
    except asyncio.CancelledError:
        if interrupt_turn_id is not None:
            subscriber.unregister_interrupt(interrupt_turn_id, request.id)
        raise
    except Exception as exc:
        if interrupt_turn_id is not None:
            subscriber.unregister_interrupt(interrupt_turn_id, request.id)
        _enqueue_ws_request_error(subscriber, request, exc, session_id=thread_id)
        return

    if interrupt_turn_id is not None:
        return
    subscriber.put({"id": request.id, "result": execution.result or {}})
    for notification in execution.post_response_notifications:
        subscriber.put(notification)


@dataclass(frozen=True, slots=True)
class _WsExecution:
    result: dict[str, Any] | None = None
    post_response_notifications: tuple[dict[str, Any], ...] = ()


class _WsRequestError(Exception):
    def __init__(
        self,
        *,
        code: int,
        message: str,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


_MAX_USER_INPUT_TEXT_CHARS = 1 << 20


def _validate_codex_user_input_limit(items: list[Any]) -> None:
    actual_chars = sum(
        len(item.text) for item in items if getattr(item, "type", None) == "text"
    )
    if actual_chars <= _MAX_USER_INPUT_TEXT_CHARS:
        return
    raise _WsRequestError(
        code=-32602,
        message=(
            "Input exceeds the maximum length of "
            f"{_MAX_USER_INPUT_TEXT_CHARS} characters."
        ),
        data={
            "input_error_code": "input_too_large",
            "max_chars": _MAX_USER_INPUT_TEXT_CHARS,
            "actual_chars": actual_chars,
        },
    )


def _attachment_filename(value: str) -> str:
    filename = PurePosixPath(value.replace("\\", "/")).name.strip()
    if filename in {"", ".", ".."}:
        raise ValueError("file input name is invalid")
    return filename


def _attachment_metadata_filename(metadata: Mapping[str, Any]) -> str:
    value = metadata.get("name")
    if not isinstance(value, str):
        raise ValueError("attachment source has no canonical filename")
    return _attachment_filename(value)


def _chat_attachment_content_href(session_id: str, attachment_id: str) -> str:
    return (
        f"/agents/sessions/{quote(session_id, safe='')}/attachments/"
        f"{quote(attachment_id, safe='')}/content"
    )


def _chat_attachment_id(source_id: str) -> str:
    prefix = "attachment:"
    if not source_id.startswith(prefix) or len(source_id) == len(prefix):
        raise _WsRequestError(
            code=-32602,
            message="Chat input source is not an attachment",
        )
    return source_id[len(prefix) :]


async def _resolve_chat_mentions(
    items: list[Any],
    *,
    actor: str,
) -> tuple[dict[str, Any], ...]:
    from vestry.runtime.plugin_mentions import get_plugin_mention

    requested: list[tuple[Literal["account", "plugin"], str]] = []
    for item in items:
        if getattr(item, "type", None) != "mention":
            continue
        path = getattr(item, "path", "")
        if not isinstance(path, str):
            raise _WsRequestError(
                code=-32602,
                message="mention path must use account://<id> or plugin://<id>",
            )
        if path.startswith("account://"):
            mention_type: Literal["account", "plugin"] = "account"
            mention_id = path.removeprefix("account://").strip()
        elif path.startswith("plugin://"):
            mention_type = "plugin"
            mention_id = path.removeprefix("plugin://").strip()
        else:
            raise _WsRequestError(
                code=-32602,
                message="mention path must use account://<id> or plugin://<id>",
            )
        if not mention_id:
            raise _WsRequestError(
                code=-32602,
                message="mention path must include an id",
            )
        requested.append((mention_type, mention_id))
    if not requested:
        return ()

    requested_account_ids = [
        mention_id
        for mention_type, mention_id in requested
        if mention_type == "account"
    ]
    visible_accounts: list[dict[str, Any]] = []
    if requested_account_ids:
        try:
            with ledger_owner_scope(actor):
                visible_accounts = await LedgerAccountRepository(
                    market_data_provider=get_market_data_engine(), owner_user_id=actor
                ).get_account_identities(requested_account_ids)
        except (TypeError, ValueError) as exc:
            raise _WsRequestError(
                code=-32602,
                message="account mention contains an invalid account id",
            ) from exc
    accounts_by_id = {str(account["id"]): account for account in visible_accounts}
    missing_ids = sorted(set(requested_account_ids).difference(accounts_by_id))
    if missing_ids:
        raise _WsRequestError(
            code=-32602,
            message="account mention no longer resolves to a visible account",
            data={"accountIds": missing_ids},
        )

    resolved: list[dict[str, Any]] = []
    for mention_type, mention_id in requested:
        if mention_type == "plugin":
            definition = get_plugin_mention(mention_id, actor=actor)
            if definition is None:
                raise _WsRequestError(
                    code=-32602,
                    message="plugin mention no longer resolves to an available plugin",
                    data={"pluginIds": [mention_id]},
                )
            resolved.append(
                {
                    "type": "plugin",
                    "id": definition.plugin_id,
                    "label_snapshot": definition.label,
                    "skill_ids": list(definition.skill_ids),
                    "plugin_namespace": definition.plugin_namespace,
                }
            )
            continue

        account = accounts_by_id[mention_id]
        resolved.append(
            {
                "type": "account",
                "id": mention_id,
                "label_snapshot": str(account["name"]),
                "account_type": account.get("type"),
                "currency_code": account.get("currency_code"),
                "card_network": account.get("card_network"),
                "card_last4": account.get("card_last4"),
                "is_system": account.get("is_system") is True,
                "system_purpose": account.get("system_purpose"),
                "managed_by_goal_id": account.get("managed_by_goal_id"),
            }
        )
    return tuple(resolved)


async def _canonical_chat_input_items(
    items: list[Any],
    mentions: tuple[dict[str, Any], ...],
    *,
    actor: str,
    session_id: str,
    workspace_service: AnalysisWorkspaceService | None,
) -> tuple[dict[str, Any], ...]:
    """Resolve immutable Chat workspace references into canonical turn input."""
    canonical: list[dict[str, Any]] = []
    mention_index = 0
    for item in items:
        dumped = item.model_dump(
            mode="json",
            by_alias=True,
            exclude_none=True,
        )
        if dumped.get("type") == "mention":
            mention = mentions[mention_index]
            mention_index += 1
            dumped = {
                "type": "mention",
                "name": mention["label_snapshot"],
                "path": f"{mention['type']}://{mention['id']}",
            }
        elif dumped.get("type") in {"image", "file"}:
            input_type = dumped["type"]
            if workspace_service is None:
                raise RuntimeError("Chat attachment workspace is unavailable")
            binding = await workspace_service.session_data_binding(
                owner_id=actor,
                session_id=session_id,
                source_id=dumped["sourceId"],
            )
            if binding is None or any(
                (
                    binding.relative_path != dumped["relativePath"],
                    binding.media_type != dumped["mediaType"],
                    binding.sha256 != dumped["sha256"],
                    binding.byte_length != dumped["byteLength"],
                )
            ):
                raise _WsRequestError(
                    code=-32602,
                    message=(
                        f"{input_type} input reference no longer resolves in this Chat"
                    ),
                )
            attachment_id = _chat_attachment_id(binding.source_id)
            if dumped["id"] != attachment_id:
                raise _WsRequestError(
                    code=-32602,
                    message=(
                        f"{input_type} input ID does not match its immutable source"
                    ),
                )
            try:
                filename = _attachment_metadata_filename(binding.metadata)
            except ValueError as exc:
                raise _WsRequestError(code=-32602, message=str(exc)) from exc
            dumped = {
                "type": input_type,
                "id": attachment_id,
                **(
                    {"detail": dumped.get("detail") or "high"}
                    if input_type == "image"
                    else {}
                ),
                "name": filename,
                "sourceId": binding.source_id,
                "relativePath": binding.relative_path,
                "mediaType": binding.media_type,
                "sha256": binding.sha256,
                "byteLength": binding.byte_length,
                **(
                    {"table": binding.metadata["table"]}
                    if "table" in binding.metadata
                    else {}
                ),
                "contentHref": _chat_attachment_content_href(
                    session_id,
                    attachment_id,
                ),
            }
        canonical.append(dumped)
    if mention_index != len(mentions):
        raise AssertionError("resolved mention count does not match Chat input")
    return tuple(canonical)


def _enqueue_ws_request_error(
    subscriber, request, exc: Exception, *, session_id: str
) -> None:
    from vestry.runtime.chat_turn_control import ChatTurnControlError

    if isinstance(exc, _WsRequestError):
        code = exc.code
        data = exc.data
        message = str(exc)
    elif isinstance(exc, ChatTurnControlError):
        code = -32600
        data = {"code": exc.code, **(exc.data or {})}
        message = str(exc)
    else:
        logger.error(
            "agents_ws_op_failed",
            method=getattr(request, "method", "unknown"),
            session_id=session_id,
            request_id=request.id,
            error=str(exc),
            exc_info=exc,
        )
        code = -32603
        data = {"code": "INTERNAL_ERROR"}
        message = "Chat request failed"
    subscriber.put(
        {
            "id": request.id,
            "error": {
                "code": code,
                "message": message,
                **({"data": data} if data is not None else {}),
            },
        }
    )


async def _execute_ws_request(
    actor_handle,
    request,
    *,
    actor: str,
    thread_id: str,
    workspace_service: AnalysisWorkspaceService | None = None,
    analysis_service: AnalysisService | None = None,
) -> _WsExecution:
    """Translate one wire method into the Chat Turn Control Interface."""
    from vestry.runtime.chat_turn_control import new_turn_id
    from vestry.runtime.session_actor import (
        ThreadForkOp,
        ThreadRevertOp,
        ToolPermissionOp,
        TurnInterruptOp,
        TurnStartOp,
        TurnSteerOp,
    )

    if isinstance(
        request,
        (
            TurnStartRequestModel,
            TurnSteerRequestModel,
            TurnInterruptRequestModel,
            ThreadForkRequestModel,
            ThreadRevertRequestModel,
            ThreadTurnsListRequestModel,
        ),
    ):
        from uuid import UUID

        from vestry.automation.session_identity import (
            canonical_automation_attempt_session_id,
        )

        def canonical_thread_id(value: str) -> str:
            try:
                return str(UUID(value))
            except (ValueError, AttributeError) as uuid_error:
                automation_session_id = canonical_automation_attempt_session_id(value)
                if automation_session_id is not None:
                    return automation_session_id
                raise uuid_error

        try:
            requested_thread_id = canonical_thread_id(request.params.thread_id)
            subscribed_thread_id = canonical_thread_id(thread_id)
        except (ValueError, AttributeError) as exc:
            raise _WsRequestError(
                code=-32600,
                message=f"invalid thread id: {exc}",
            ) from exc
        if requested_thread_id != subscribed_thread_id:
            from vestry.runtime.chat_turn_control import ChatTurnControlError

            raise ChatTurnControlError(
                "THREAD_MISMATCH",
                "request threadId does not match the subscribed thread",
                data={"subscribedThreadId": thread_id},
            )

    if isinstance(request, ThreadTurnsListRequestModel):
        from vestry.runtime.chat_protocol import protocol_record_notification

        snapshot = await actor_handle.replay_snapshot(
            user_id=actor,
            limit=request.params.limit,
            before_sequence=request.params.before_sequence,
        )
        notifications = []
        async for page in actor_handle.fetch_replay_pages(
            user_id=actor,
            through_sequence=snapshot.through_sequence,
            turn_ids=snapshot.visible_turn_ids,
        ):
            for record in page:
                notification = protocol_record_notification(record)
                if notification is not None:
                    notifications.append(notification)
        state = await _build_ws_session_state(
            thread_id,
            analysis_service=analysis_service,
            actor=actor,
            active_tip_turn_id=(
                snapshot.visible_turn_ids[-1] if snapshot.visible_turn_ids else None
            ),
            active_turn_id=snapshot.active_turn_id,
            visible_turn_ids=snapshot.visible_turn_ids,
        )
        return _WsExecution(
            result={
                "notifications": notifications,
                "historyRevision": snapshot.last_revert_sequence,
                "sessionState": state,
                "beforeSequence": snapshot.before_sequence,
                "hasMore": snapshot.has_more,
            }
        )

    if isinstance(request, TurnStartRequestModel):
        _validate_codex_user_input_limit(request.params.input)
        run_id = new_turn_id()
        received_at_ns = time.monotonic_ns()
        from vestry.orchestrator.chat_model_modes import (
            provider_options_for_chat_model_mode,
            resolve_chat_turn_model,
        )

        params = request.params
        profile = resolve_chat_turn_model(params.model, params.effort)
        image_count = sum(item.type == "image" for item in params.input)
        transport_metadata = dict(params.responsesapi_client_metadata or {})
        financial_mission_metadata: dict[str, str | int] = {}
        active_ledger_id = transport_metadata.get("active_ledger_id")
        financial_mission_mode = transport_metadata.get("financial_mission_mode")
        if financial_mission_mode is not None:
            if not settings.financial_missions_enabled:
                raise _WsRequestError(
                    code=-32602,
                    message="Financial Missions are disabled",
                )
            if financial_mission_mode != "required":
                raise _WsRequestError(
                    code=-32602,
                    message="financial_mission_mode must be 'required'",
                )
            # Optional provenance: authored suggested tasks carry their id so the
            # planning prompt and idempotency key can reference the workflow.
            source_id = transport_metadata.get("financial_mission_source_id")
            reporting_context = await LedgerRepository(
                owner_user_id=actor
            ).find_existing_reporting_context()
            if reporting_context is None:
                raise _WsRequestError(
                    code=-32603,
                    message="Financial Mission requires an existing Ledger",
                )
            # The authenticated owner-scoped canonical Ledger is authoritative.
            # Do not accept an arbitrary client-provided Ledger for a Mission.
            active_ledger_id = reporting_context.ledger_id
            financial_mission_metadata = {
                "financial_mission_mode": "required",
                **(
                    {"financial_mission_source_id": source_id}
                    if source_id is not None
                    else {}
                ),
            }
        mentions = await _resolve_chat_mentions(params.input, actor=actor)
        canonical_input = await _canonical_chat_input_items(
            params.input,
            mentions,
            actor=actor,
            session_id=thread_id,
            workspace_service=workspace_service,
        )
        input_items = canonical_input
        query_parts = [item.text for item in params.input if item.type == "text"]
        query = "\n".join(query_parts)
        if not query:
            query = " ".join(f"@{mention['label_snapshot']}" for mention in mentions)
        if not query and image_count:
            query = "Analyze the attached image."
        if not query and any(item.type == "file" for item in params.input):
            query = "Analyze the attached files."
        submission = actor_handle.submit(
            TurnStartOp(
                kind="turn/start",
                query=query,
                actor=actor,
                user_id=actor,
                provider=profile.provider.value,
                provider_model=profile.provider_model,
                provider_options=provider_options_for_chat_model_mode(profile.id),
                current_route=transport_metadata.get("current_route"),
                active_ledger_id=active_ledger_id,
                enable_web_search=transport_metadata.get("enable_web_search") == "true",
                mentions=mentions,
                run_id=run_id,
                received_at_ns=received_at_ns,
                runtime_metadata={
                    "model_profile_id": profile.id,
                    "ephemeral": transport_metadata.get("ephemeral") == "true",
                    "client_user_message_id": params.client_user_message_id,
                    "client_sent_at_ms": transport_metadata.get("client_sent_at_ms"),
                    **financial_mission_metadata,
                },
                client_user_message_id=params.client_user_message_id,
                input_items=input_items,
            )
        )
        completed = await submission
        if completed.error is not None:
            raise completed.error
        return _WsExecution(completed.result)
    if isinstance(request, TurnSteerRequestModel):
        _validate_codex_user_input_limit(request.params.input)
        params = request.params
        if not params.expected_turn_id:
            raise _WsRequestError(
                code=-32600,
                message="expectedTurnId must not be empty",
            )
        if not params.input:
            raise _WsRequestError(
                code=-32600,
                message="input must not be empty",
            )
        # A steer is still a user-authored Chat message. Resolve its mentions at
        # the same server trust boundary as turn/start so a client cannot smuggle
        # an unavailable plugin (or an account it cannot see) into the active run.
        mentions = await _resolve_chat_mentions(params.input, actor=actor)
        canonical_input = await _canonical_chat_input_items(
            params.input,
            mentions,
            actor=actor,
            session_id=thread_id,
            workspace_service=workspace_service,
        )
        submission = actor_handle.submit(
            TurnSteerOp(
                kind="turn/steer",
                actor=actor,
                user_id=actor,
                expected_turn_id=params.expected_turn_id,
                client_user_message_id=params.client_user_message_id,
                input_items=canonical_input,
            )
        )
        completed = await submission
        if completed.error is not None:
            raise completed.error
        return _WsExecution(completed.result)
    if isinstance(request, ThreadRevertRequestModel):
        completed = await actor_handle.submit(
            ThreadRevertOp(
                kind="thread/revert",
                actor=actor,
                before_turn_id=request.params.before_turn_id,
            )
        )
        if completed.error is not None:
            raise completed.error
        return _WsExecution(completed.result)
    if isinstance(request, ThreadForkRequestModel):
        params = request.params
        source_config = await actor_handle.thread_runtime_config()
        completed = await actor_handle.submit(
            ThreadForkOp(
                kind="thread/fork",
                actor=actor,
                new_thread_id=new_turn_id(),
                metadata=source_config,
                last_turn_id=params.last_turn_id,
                before_turn_id=params.before_turn_id,
                attachment_source_ids=frozenset(params.attachment_source_ids),
            )
        )
        if completed.error is not None:
            raise completed.error
        fork = (completed.result or {}).get("fork")
        if fork is None:
            raise RuntimeError("thread fork admission returned no fork")
        created_at = int(fork.created_at.timestamp())
        model = str(source_config["model"])
        model_provider = str(source_config["modelProvider"])
        cwd = str(source_config["cwd"])
        turns = (
            []
            if params.exclude_turns
            else await actor_handle.codex_full_turns_wire(
                fork.turns, thread_id=fork.thread_id
            )
        )
        from vestry import __version__

        thread = {
            "id": fork.thread_id,
            "extra": None,
            "sessionId": fork.session_id,
            "forkedFromId": fork.forked_from_id,
            "parentThreadId": None,
            "preview": fork.preview,
            "ephemeral": False,
            "section": None,
            "sectionEnteredAt": None,
            "historyMode": source_config["historyMode"],
            "modelProvider": model_provider,
            "createdAt": created_at,
            "updatedAt": created_at,
            "recencyAt": created_at,
            "status": {"type": "idle"},
            "path": None,
            "cwd": cwd,
            "cliVersion": __version__,
            "source": "appServer",
            "canAcceptDirectInput": True,
            "threadSource": source_config["threadSource"],
            "agentNickname": None,
            "agentRole": None,
            "gitInfo": None,
            "name": source_config["name"],
            "turns": turns,
        }
        response = {
            "thread": thread,
            "model": model,
            "modelProvider": model_provider,
            "serviceTier": source_config["serviceTier"],
            "cwd": cwd,
            "runtimeWorkspaceRoots": source_config["runtimeWorkspaceRoots"],
            "instructionSources": source_config["instructionSources"],
            "approvalPolicy": source_config["approvalPolicy"],
            "approvalsReviewer": source_config["approvalsReviewer"],
            "sandbox": source_config["sandbox"],
            "activePermissionProfile": source_config["activePermissionProfile"],
            "reasoningEffort": source_config["reasoningEffort"],
            "multiAgentMode": "explicitRequestOnly",
        }
        return _WsExecution(
            response,
            post_response_notifications=(
                {"method": "thread/started", "params": {"thread": thread}},
            ),
        )
    elif isinstance(request, LatencyObservationRequestModel):
        from vestry.runtime.run_latency import run_latency_registry

        params = request.params
        run_latency_registry.observe_elapsed(
            params.run_id,
            params.milestone,
            elapsed_ms=params.elapsed_ms,
            required_attributes={
                "client_user_message_id": params.client_turn_id,
                "user_id": actor,
                "session_id": thread_id,
            },
        )
        return _WsExecution()
    if isinstance(request, TurnInterruptRequestModel):
        params = request.params
        submission = actor_handle.submit(
            TurnInterruptOp(
                kind="turn/interrupt",
                actor=actor,
                turn_id=params.turn_id,
            )
        )
        completed = await submission
        if completed.error is not None:
            raise completed.error
        return _WsExecution(completed.result)
    if isinstance(request, ToolPermissionRequestModel):
        params = request.params
        completed = await actor_handle.submit(
            ToolPermissionOp(
                kind="tool_permission",
                call_id=params.call_id,
                approved=params.approved,
                actor=actor,
                user_id=actor,
                answers=params.answers,
            )
        )
        if completed.error is not None:
            raise completed.error
        return _WsExecution(completed.result)
    raise TypeError(f"Unsupported WS request: {type(request).__name__}")


# =============================================================================
# Chat endpoints
# =============================================================================
# VES-168 hard cut: the chat runtime moved to the `/agents/ws` WebSocket
# session actor (see above). The legacy SSE endpoints (`/analyze/sse`,
# `/.../edit/sse`, `/.../regenerate/sse`, `/tool-permissions/resolve[/sse]`)
# and the single-proposal `/approve` JSON route were removed. User turns,
# thread forks, and tool-permission resolution are typed WS requests.
# Proposal-group endpoints below are the sole approval surface.


@router.get(
    "/proposal-approval-preferences", response_model=ProposalApprovalPreferences
)
async def get_proposal_approval_preferences(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> ProposalApprovalPreferences:
    return await proposal_service.get_approval_preferences(actor=current_user.actor)


@router.put(
    "/proposal-approval-preferences", response_model=ProposalApprovalPreferences
)
async def set_proposal_approval_preferences(
    body: ProposalApprovalPreferenceUpdate,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> ProposalApprovalPreferences:
    # Authenticated UI setting only. There is deliberately no model-callable
    # tool that can grant itself automatic proposal approval.
    return await proposal_service.set_approval_mode(
        actor=current_user.actor, mode=body.mode
    )


@router.post(
    "/sessions/{session_id}/attachments",
    response_model=ChatAttachmentReferenceModel,
)
async def upload_chat_attachment(
    session_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    workspace_service: Annotated[
        AnalysisWorkspaceService,
        Depends(get_analysis_workspace_service),
    ],
    file: UploadFile = File(..., description="Chat workspace file"),
) -> ChatAttachmentReferenceModel:
    """Stage one immutable file until a turn that references it is admitted."""

    try:
        filename = _attachment_filename(file.filename or "")
        if len(filename) > 255:
            raise ValueError("Attachment filename is too long")
        attachment_id = uuid.uuid4().hex
        media_type = (file.content_type or "application/octet-stream").lower()
        binding = await workspace_service.stage_session_data_file(
            owner_id=current_user.actor,
            session_id=session_id,
            source_id=f"attachment:{attachment_id}",
            relative_path=f"attachments/{attachment_id}-{filename}",
            media_type=media_type,
            handle=file.file,
            metadata={"kind": "chat_file", "name": filename},
        )
    except AnalysisWorkspaceResourceLimitError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (AnalysisWorkspaceError, OSError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ChatAttachmentReferenceModel(
        id=attachment_id,
        name=filename,
        mediaType=binding.media_type,
        sourceId=binding.source_id,
        relativePath=binding.relative_path,
        sha256=binding.sha256,
        byteLength=binding.byte_length,
        table=binding.metadata.get("table"),
        contentHref=_chat_attachment_content_href(session_id, attachment_id),
    )


@router.get(
    "/sessions/{session_id}/artifacts",
    response_model=list[ChatAttachmentReferenceModel],
)
async def list_chat_artifacts(
    session_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    workspace_service: Annotated[
        AnalysisWorkspaceService, Depends(get_analysis_workspace_service)
    ],
) -> list[ChatAttachmentReferenceModel]:
    """List committed uploads and published outputs from the owned session catalog."""
    bindings, artifacts = await workspace_service.session_file_catalog(
        owner_id=current_user.actor,
        session_id=session_id,
    )
    files = [
        ChatAttachmentReferenceModel(
            id=binding.source_id.removeprefix("attachment:"),
            name=str(
                binding.metadata.get("name")
                or binding.metadata.get("filename")
                or PurePosixPath(binding.relative_path).name
            ),
            mediaType=binding.media_type,
            sourceId=binding.source_id,
            relativePath=binding.relative_path,
            sha256=binding.sha256,
            byteLength=binding.byte_length,
            contentHref=_chat_attachment_content_href(
                session_id, binding.source_id.removeprefix("attachment:")
            ),
        )
        for binding in bindings
        if binding.source_id.startswith(("attachment:", "gmail-", "messages-image-"))
    ]
    for stored in artifacts:
        artifact = stored.artifact
        identity = hashlib.sha256(
            f"{stored.workspace_id}:{stored.execution_id}:{artifact.artifact_id}".encode()
        ).hexdigest()
        files.append(
            ChatAttachmentReferenceModel(
                id=identity,
                name=PurePosixPath(artifact.relative_path).name,
                mediaType=artifact.mime_type,
                sourceId=f"artifact:{identity}",
                relativePath=artifact.relative_path,
                sha256=artifact.sha256,
                byteLength=artifact.byte_length,
                contentHref=(
                    f"/agents/sessions/{quote(session_id, safe='')}/analysis-artifacts/"
                    f"{quote(stored.workspace_id, safe='')}/"
                    f"{quote(stored.execution_id, safe='')}/"
                    f"{quote(artifact.artifact_id, safe='')}"
                ),
            )
        )
    return files


@router.delete(
    "/sessions/{session_id}/attachments/{attachment_id}",
    status_code=204,
)
async def discard_chat_attachment(
    session_id: str,
    attachment_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    workspace_service: Annotated[
        AnalysisWorkspaceService,
        Depends(get_analysis_workspace_service),
    ],
) -> Response:
    """Discard a staged attachment that has not entered canonical history."""

    await workspace_service.discard_staged_session_data_files(
        owner_id=current_user.actor,
        session_id=session_id,
        source_ids=frozenset({f"attachment:{attachment_id}"}),
    )
    return Response(status_code=204)


@router.get(
    "/sessions/{session_id}/attachments/{attachment_id}/content",
    include_in_schema=False,
)
async def read_chat_attachment_content(
    session_id: str,
    attachment_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    workspace_service: Annotated[
        AnalysisWorkspaceService,
        Depends(get_analysis_workspace_service),
    ],
) -> StreamingResponse:
    """Stream an owned staged or committed attachment by immutable identity."""

    opened = await workspace_service.open_session_data_file(
        owner_id=current_user.actor,
        session_id=session_id,
        source_id=attachment_id
        if attachment_id.startswith(("gmail-", "messages-image-"))
        else f"attachment:{attachment_id}",
    )
    if opened is None:
        raise HTTPException(status_code=404, detail="Chat attachment not found")
    data_file, handle = opened
    filename = str(
        data_file.metadata.get("name")
        or data_file.metadata.get("filename")
        or attachment_id
    )
    return StreamingResponse(
        _stream_analysis_artifact(handle),
        media_type=data_file.media_type,
        headers={
            "ETag": f'"{data_file.sha256}"',
            "Content-Length": str(data_file.byte_length),
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(filename)}",
        },
    )


async def _stream_analysis_artifact(handle: BinaryIO) -> AsyncIterator[bytes]:
    try:
        while chunk := await asyncio.to_thread(handle.read, 64 * 1024):
            yield chunk
    finally:
        await asyncio.to_thread(handle.close)


@router.get(
    "/proposal-groups/{group_id}",
    response_model=ProposalGroupResponse,
)
async def get_proposal_group(
    group_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    proposal_service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    doc = await proposal_service.get_group_document(
        group_id,
        actor=current_user.actor,
    )
    if doc is None:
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
    proposal_service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    try:
        doc = await proposal_service.approve_all(
            group_id,
            actor=current_user.actor,
            expected_version=body.expected_version,
        )
    except ProposalVersionConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "version_conflict",
                "proposal_group": document_to_proposal_group_api(exc.document),
            },
        )  # type: ignore[return-value]
    except StaleSubscriptionVersionError as exc:
        logger.warning(
            "proposal_approval_conflict",
            group_id=group_id,
            reason="subscription_changed",
            error=str(exc),
        )
        raise HTTPException(
            status_code=409,
            detail=(
                "The subscription changed after this proposal was prepared. "
                "Prepare a new proposal with all requested changes in one card."
            ),
        ) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        logger.warning(
            "proposal_approval_conflict",
            group_id=group_id,
            reason="business_conflict",
            error=str(exc),
        )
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
    proposal_service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    try:
        doc = await proposal_service.reject_all(
            group_id,
            actor=current_user.actor,
            expected_version=body.expected_version,
        )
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
    proposal_service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    try:
        doc = await proposal_service.approve_item(
            group_id,
            item_id,
            actor=current_user.actor,
            expected_version=body.expected_version,
            patch=body.patch,
            supersede_pending_siblings=body.supersede_pending_siblings,
        )
    except ProposalVersionConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "version_conflict",
                "proposal_group": document_to_proposal_group_api(exc.document),
            },
        )  # type: ignore[return-value]
    except StaleSubscriptionVersionError as exc:
        logger.warning(
            "proposal_approval_conflict",
            group_id=group_id,
            item_id=item_id,
            reason="subscription_changed",
            error=str(exc),
        )
        raise HTTPException(
            status_code=409,
            detail=(
                "The subscription changed after this proposal was prepared. "
                "Prepare a new proposal with all requested changes in one card."
            ),
        ) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        logger.warning(
            "proposal_approval_conflict",
            group_id=group_id,
            item_id=item_id,
            reason="business_conflict",
            error=str(exc),
        )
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
    proposal_service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    try:
        doc = await proposal_service.reject_item(
            group_id,
            item_id,
            actor=current_user.actor,
            expected_version=body.expected_version,
        )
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
    proposal_service: Annotated[ProposalService, Depends(get_proposal_service)],
) -> ProposalGroupResponse:
    try:
        doc = await proposal_service.edit_item(
            group_id,
            item_id,
            actor=current_user.actor,
            patch=body.patch,
            expected_version=body.expected_version,
        )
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
    memory_service: Annotated[RuntimeStore | None, Depends(get_runtime_store)],
) -> ToolExecuteResponse:
    """Execute a registered read-only local tool outside the model runtime."""

    _require_tool_playground_admin(current_user)

    tool_def = registry.get(body.tool_name.strip())
    if tool_def is None:
        raise HTTPException(status_code=404, detail="Tool is not registered.")

    admission = _tool_playground_admission(tool_def)
    if admission.disabled_reason is not None:
        raise HTTPException(status_code=403, detail=admission.disabled_reason)

    handler = tool_def.custom_handler
    if handler is None:
        raise HTTPException(
            status_code=403,
            detail="No local handler is registered for direct execution.",
        )
    try:
        arguments = validate_tool_arguments(tool_def, body.arguments)
    except ToolInvocationResolutionError as exc:
        error = exc.outcome(tool_def.name).public_payload()
        raise HTTPException(
            status_code=422,
            detail={
                "error": True,
                "kind": "tool_invocation_resolution_error",
                "summary": error["summary"],
                "retryable": error["retryable"],
                **error["recovery"],
            },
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
    proof_tasks: ToolResultProofTaskRegistry = {}

    async def persist_source_snapshot(
        snapshot: ToolResultSnapshot,
    ) -> ToolResultProofPersistenceResult:
        if memory_service is None:
            return ToolResultProofPersistenceResult(
                status="missing",
                attempts=1,
                last_error_type="ProofStoreUnavailable",
            )
        return await persist_tool_result_snapshot_with_retry(
            snapshot,
            save_snapshot=memory_service.save_tool_result_snapshot,
        )

    async def resolve_source_snapshots(
        proof_refs: tuple[ToolResultProofRef, ...],
    ) -> tuple[ToolResultSnapshot, ...]:
        if memory_service is None:
            raise RuntimeError("Tool source snapshot store is unavailable")
        return await memory_service.get_tool_result_snapshots_for_proofs(
            session_id=playground_session_id,
            proof_refs=proof_refs,
            user_id=current_user.actor,
        )

    runtime_handler = build_runtime_tool_handlers(
        custom_tool_handlers={tool_def.name: handler},
        attribution_run=attribution_run,
        tool_defs=(tool_def,),
        source_snapshot_sink=persist_source_snapshot,
        source_snapshot_tasks=proof_tasks,
        source_snapshot_resolver=resolve_source_snapshots,
        snapshot_user_id=current_user.actor,
    )[tool_def.name]

    started_at = time.perf_counter()
    try:
        with ledger_owner_scope(current_user.actor):
            outcome = await runtime_handler(arguments, call_id=call_id)
    except ToolRuntimeFatalError:
        raise
    except Exception as exc:
        outcome = ToolOutcome.handler_failed(
            tool_name=tool_def.name,
            error_type=type(exc).__name__,
            execution_mode=tool_def.execution_mode,
        )
    # This endpoint returns one response, so it owns completion of the same
    # proof task that the streaming runtime publishes asynchronously.
    proof_task = proof_tasks.get(call_id)
    proof_result = await proof_task if proof_task is not None else None
    duration_ms = int((time.perf_counter() - started_at) * 1000)
    summary = outcome.summary
    status = outcome.event_status
    evidence = _tool_materialized_evidence(outcome)
    if evidence:
        effective_proof = proof_result or ToolResultProofPersistenceResult(
            status="missing",
            attempts=1,
            last_error_type="ProofPersistenceNotAttempted",
        )
        proof = ToolProofStatus(
            status=effective_proof.status,
            attempts=effective_proof.attempts,
            last_error_type=effective_proof.last_error_type,
        )
    else:
        proof = ToolProofStatus(status="not_required", attempts=0)
    public_output = outcome.public_payload()
    projected_output = (
        project_tool_model_output(public_output, tool_def)
        if body.projection == "analysis"
        else project_model_output(public_output, body.projection)
    )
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
        proof=proof,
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
        SessionReadStateStore | None,
        Depends(get_session_read_state_store),
    ],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SessionReadStateResponse:
    """Advance the authenticated user's cursor through rendered session activity."""
    try:
        if service is None:
            raise SessionHistoryUnavailable("session read state unavailable")
        state = await service.mark_read(
            session_id=session_id,
            user_id=current_user.actor,
            through_global_seq=body.through_global_seq,
        )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Session read state unavailable",
        ) from exc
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
    try:
        state = await service.update_session_organization(
            session_id,
            user_id=current_user.actor,
            is_pinned=body.is_pinned,
            is_archived=body.is_archived,
        )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Session organization unavailable",
        ) from exc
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
    try:
        titles, statuses = await service.get_session_title_lookup(
            body.session_ids,
            user_id=current_user.actor,
        )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Session title lookup unavailable",
        ) from exc
    return SessionTitleLookupResponse(titles=titles, statuses=statuses)


@router.post(
    "/sessions/{session_id}/runs/{run_id}/evidence",
    response_model=EvidenceResolveResponse,
)
async def resolve_run_evidence(
    session_id: str,
    run_id: str,
    body: EvidenceResolveRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[RuntimeStore | None, Depends(get_runtime_store)],
) -> EvidenceResolveResponse:
    if memory_service is None:
        raise HTTPException(status_code=503, detail="Runtime store unavailable")
    try:
        evidence = await ChatRunEventStore(memory=memory_service).resolve_evidence(
            user_id=current_user.actor,
            session_id=session_id,
            run_id=run_id,
            frontier_version=body.frontier_version,
            references=body.references,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail="Evidence frontier not found"
        ) from exc
    return EvidenceResolveResponse(evidence=evidence)


@router.get(
    "/runs/{run_id}/accounting-barrier",
    response_model=RunAccountingBarrierResponse,
)
async def get_run_accounting_barrier(
    run_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    memory_service: Annotated[RuntimeStore | None, Depends(get_runtime_store)],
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
    try:
        await service.set_session_title(
            session_id,
            body.title.strip(),
            user_id=current_user.actor,
        )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Session title update unavailable",
        ) from exc
    return {"status": "ok"}


@router.delete(
    "/sessions/{session_id}",
    response_model=SessionDeleteResponse,
)
async def delete_session(
    session_id: str,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    workspace_service: Annotated[
        AnalysisWorkspaceService,
        Depends(get_analysis_workspace_service),
    ],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SessionDeleteResponse:
    """Stop session analysis, delete the Chat, then remove its workspaces."""
    from vestry.runtime.chat_turn_control import ChatTurnControlError

    try:
        owned = await service.session_exists(
            session_id,
            user_id=current_user.actor,
        )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Session store unavailable",
        ) from exc
    manager = get_session_manager()
    if manager is not None:
        try:
            await manager.close_for_delete(
                session_id,
                owner_user_id=current_user.actor,
            )
        except ChatTurnControlError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        workspace_ids = await workspace_service.prepare_session_deletion(
            owner_id=current_user.actor,
            session_id=session_id,
        )
    except (
        ProcessError,
        AnalysisWorkspaceError,
        OSError,
        ValueError,
    ) as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "session_analysis_prepare_failed",
                "message": "Analysis cleanup could not be prepared.",
            },
        ) from exc

    deleted = 0
    if owned:
        try:
            deleted = await service.delete_session(
                session_id,
                user_id=current_user.actor,
            )
        except SessionHistoryUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail="Session store unavailable",
            ) from exc

    try:
        await workspace_service.commit_session_deletion(
            workspace_ids=workspace_ids,
        )
    except (ProcessError, AnalysisWorkspaceError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "session_analysis_cleanup_pending",
                "message": "Analysis cleanup is pending; retry session deletion.",
            },
        ) from exc
    return SessionDeleteResponse(deleted=deleted)


@router.get(
    "/sessions/{session_id}/history",
)
async def get_session_history(
    session_id: str,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    limit: int = 50,
    preview: bool = False,
    document_id: str | None = None,
) -> list[dict]:
    """
    Get conversation history for a specific session.

    Returns:
        Interactions with query, canonical document and attribution, ordered by time.
    """
    try:
        return await service.get_session_history(
            session_id=session_id,
            limit=limit,
            **({"document_id": document_id} if document_id is not None else {}),
            user_id=current_user.actor,
            **({"preview": True} if preview else {}),
        )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "session_history_unavailable",
                "message": "Chat history is temporarily unavailable.",
            },
        ) from exc


@router.get(
    "/sessions/{session_id}/analysis-artifacts/"
    "{workspace_id}/{execution_id}/{artifact_id}",
    response_class=StreamingResponse,
)
async def get_analysis_artifact(
    session_id: str,
    workspace_id: str,
    execution_id: str,
    artifact_id: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    workspace_service: Annotated[
        AnalysisWorkspaceService,
        Depends(get_analysis_workspace_service),
    ],
) -> StreamingResponse:
    """Stream one immutable analysis artifact from an owner-scoped session."""

    try:
        owned = await service.session_exists(
            session_id,
            user_id=current_user.actor,
        )
    except SessionHistoryUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Session store unavailable",
        ) from exc
    if not owned:
        raise HTTPException(status_code=404, detail="Analysis artifact not found")

    expected_session_scope_id = analysis_session_scope_id(
        owner_id=current_user.actor,
        session_id=session_id,
    )
    try:
        artifact, handle = await asyncio.to_thread(
            workspace_service.resolve_artifact,
            workspace_id,
            execution_id,
            artifact_id,
            expected_session_scope_id=expected_session_scope_id,
        )
    except (AnalysisWorkspaceError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=404,
            detail="Analysis artifact not found",
        ) from exc
    filename = PurePosixPath(artifact.relative_path).name
    encoded_filename = quote(filename)
    content_disposition = (
        f"inline; filename*=utf-8''{encoded_filename}"
        if encoded_filename != filename
        else f'inline; filename="{filename}"'
    )
    return StreamingResponse(
        _stream_analysis_artifact(handle),
        media_type=artifact.mime_type,
        headers={
            "Cache-Control": "private, no-store",
            "ETag": f'"{artifact.sha256}"',
            "Content-Disposition": content_disposition,
            "Content-Length": str(artifact.byte_length),
        },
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
    memory_service: Annotated[RuntimeStore | None, Depends(get_runtime_store)],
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
    memory_service: Annotated[RuntimeStore | None, Depends(get_runtime_store)],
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
    memory_service: Annotated[RuntimeStore | None, Depends(get_runtime_store)],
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
# Runtime skills
# =============================================================================


@router.get(
    "/skills/catalog",
    response_model=SkillCatalogResponse,
)
async def get_skills_catalog(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> SkillCatalogResponse:
    """List the built-in runtime skill catalog."""
    _ = current_user
    registry = get_skill_registry()
    items: list[SkillCatalogItem] = []
    for manifest in registry.manifests_in_listing_order():
        items.append(
            SkillCatalogItem(
                id=manifest.id,
                display_name=manifest.display_name,
                domain=manifest.domain,
                description=manifest.description,
                when_to_use=manifest.when_to_use,
                body_markdown=registry.load_body(manifest.id) or "",
                source_files=list(registry.list_source_files(manifest.id)),
                allowed_tools=list(manifest.allowed_tools),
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
                mode=binding.mode,
            )
        )
    options = [
        ModelOptionSchema(
            provider=option.provider,
            model=option.model,
            label=(
                option.label.removesuffix(" (API key)")
                if settings.inference_mode == "managed"
                else option.label
            ),
            key=option.key,
        )
        for option in MODEL_OPTIONS
        if option.key in allowed
        and (settings.inference_mode != "managed" or option.provider != "chatgpt")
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
    memory_service: Annotated[
        ModelPreferencesRepository,
        Depends(get_model_preferences_repository),
    ],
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
    memory_service: Annotated[
        ModelPreferencesRepository,
        Depends(get_model_preferences_repository),
    ],
) -> ModelPreferencesResponse:
    scope = set(body.scope) if body.scope is not None else None
    if scope is not None:
        for key in scope:
            try:
                definition = get_slot_definition(ModelSlot(key))
            except (ValueError, KeyError) as exc:
                raise HTTPException(
                    status_code=400, detail=f"Unknown model slot: {key}"
                ) from exc
            if not definition.user_configurable:
                raise HTTPException(
                    status_code=400, detail=f"Model slot is not configurable: {key}"
                )
        if any(entry.slot not in scope for entry in body.slots):
            raise HTTPException(
                status_code=400, detail="Model update is outside its scope"
            )
    overrides: dict[ModelSlot, SlotOverride] = {}
    for entry in body.slots:
        try:
            slot = ModelSlot(entry.slot)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail=f"Unknown model slot: {entry.slot}"
            ) from exc
        try:
            definition = get_slot_definition(slot)
        except KeyError as exc:
            raise HTTPException(
                status_code=400, detail=f"Unknown model slot: {entry.slot}"
            ) from exc
        if not definition.user_configurable:
            continue
        key = f"{entry.provider}:{entry.model}"
        from vestry.runtime.model_routing.catalog import model_allowed_for_slot

        if not model_allowed_for_slot(definition, entry.provider, entry.model):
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
                resolve_chat_model_mode_strict,
            )

            try:
                profile = resolve_chat_model_mode_strict(mode)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail=f"Unknown model mode: {mode}"
                ) from exc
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
    if scope is not None:
        await memory_service.replace_user_model_preference_slots(
            current_user.actor, sorted(scope), prefs.to_payload()
        )
        return _model_preferences_response(
            await load_user_model_preferences(memory_service, actor=current_user.actor)
        )
    await save_user_model_preferences(
        memory_service,
        actor=current_user.actor,
        prefs=prefs,
    )
    return _model_preferences_response(prefs)
