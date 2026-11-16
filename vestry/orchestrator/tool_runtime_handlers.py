from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from functools import partial
from types import MappingProxyType
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, ValidationError
from pydantic_core import to_jsonable_python

from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.contracts import EvidenceDraft, EvidenceReference
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import (
    TOOL_RESULT_PROOF_ATTEMPT_TIMEOUT_SECONDS,
    ToolResultProofPersistenceResult,
    ToolResultProofRef,
    ToolResultSnapshot,
)
from vestry.attribution.tool_evidence import (
    MaterializedToolEvidence,
    ToolResultContent,
    source_revision_for_tool_result,
    tool_result_payload_hash,
)
from vestry.automation.publication import AutomationFinalizationDraft
from vestry.logging import get_logger
from vestry.orchestrator.mission_tool_outcomes import (
    financial_mission_conflict_outcome,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    LazyToolHandlerBindings,
    PreparedToolArguments,
    ToolDef,
    ToolHandler,
    ToolInputContractError,
    ToolInputRepairError,
    ToolOutputContractError,
    ToolResultPublication,
    ToolResultSnapshotPolicy,
    ToolRuntimePreparationContext,
    ToolSourceSnapshotResolver,
    mark_runtime_tool_handler_wrapper,
    render_json_path,
)
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.orchestrator.tool_outcome import (
    ToolDependencyUnavailableError,
    ToolHandlerExecutionState,
    ToolOutcome,
    ToolOutcomeKind,
    ToolPermissionPreparationError,
    ToolResponseAction,
    ToolRuntimeFatalError,
    ToolSideEffectState,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest, ToolRegistry
from vestry.orchestrator.tool_runtime_context import (
    ToolInvocationContext,
    get_active_tool_runtime_state,
    reset_active_tool_invocation_context,
    set_active_tool_invocation_context,
)
from vestry.orchestrator.tool_scheduler import get_active_tool_provider_turn
from vestry.query_session import QuerySession, query_session_scope, writing_scope
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableToolExecutionAttempt,
)

logger = get_logger(__name__)


class RuntimeToolHandler(Protocol):
    """A tool handler bound to the provider's stable invocation identity."""

    def __call__(
        self,
        arguments: dict[str, Any],
        *,
        call_id: str,
    ) -> Awaitable[ToolOutcome]: ...


class _InternalRuntimeToolHandler(Protocol):
    """Re-entrant handler contract used by read singleflight leaders."""

    def __call__(
        self,
        arguments: dict[str, Any],
        *,
        call_id: str,
        _singleflight: bool = True,
        _provider_turn: int | None = None,
        _execution_mode: ExecutionMode | None = None,
        _attempt: DurableToolExecutionAttempt | None = None,
    ) -> Awaitable[ToolOutcome]: ...


ToolResultSnapshotSink = Callable[
    [ToolResultSnapshot],
    Awaitable[ToolResultProofPersistenceResult],
]
ToolResultProofTaskRegistry = dict[
    str,
    asyncio.Task[ToolResultProofPersistenceResult],
]


@dataclass(slots=True)
class _ReadFlight:
    task: asyncio.Task[ToolOutcome]
    leader_attempt_id: UUID | None = None
    waiters: int = 0


def _observe_flight_completion(task: asyncio.Task[ToolOutcome]) -> None:
    if not task.cancelled():
        task.exception()


def _observe_proof_completion(
    task: asyncio.Task[ToolResultProofPersistenceResult],
) -> None:
    if not task.cancelled():
        task.exception()


async def _persist_source_snapshot_in_background(
    *,
    snapshot: ToolResultSnapshot,
    sink: ToolResultSnapshotSink,
) -> ToolResultProofPersistenceResult:
    """Run one bounded proof write without failing the live tool-result path."""

    try:
        result = await sink(snapshot)
        if not isinstance(result, ToolResultProofPersistenceResult):
            raise TypeError("tool result snapshot sink returned an invalid result")
        if result.status == "missing":
            logger.warning(
                "tool_result_proof_missing",
                run_id=snapshot.run_id,
                call_id=snapshot.call_id,
                tool_name=snapshot.tool_name,
                attempts=result.attempts,
                error_type=result.last_error_type,
            )
        return result
    except Exception as exc:
        logger.warning(
            "tool_result_snapshot_persistence_state",
            proof_status="missing",
            run_id=snapshot.run_id,
            call_id=snapshot.call_id,
            tool_name=snapshot.tool_name,
            error_type=type(exc).__name__,
        )
        return ToolResultProofPersistenceResult(
            status="missing",
            attempts=1,
            last_error_type=type(exc).__name__,
        )


def _schedule_source_snapshot_persistence(
    *,
    snapshot: ToolResultSnapshot,
    sink: ToolResultSnapshotSink,
    registry: ToolResultProofTaskRegistry | None,
) -> asyncio.Task[ToolResultProofPersistenceResult]:
    existing = registry.get(snapshot.call_id) if registry is not None else None
    if existing is not None:
        return existing
    task = asyncio.create_task(
        _persist_source_snapshot_in_background(snapshot=snapshot, sink=sink),
        name=f"vestry-tool-proof:{snapshot.run_id}:{snapshot.call_id}",
    )
    task.add_done_callback(_observe_proof_completion)
    if registry is not None:
        registry[snapshot.call_id] = task
    return task


async def _resolve_replayed_proof(
    *,
    reference: ToolResultProofRef,
    resolver: ToolSourceSnapshotResolver | None,
    user_id: str | None,
    session_id: str,
    tool_name: str,
    output: dict[str, Any],
) -> ToolResultProofPersistenceResult:
    """Recover proof availability from storage without repeating a tool write."""

    try:
        if resolver is None or not user_id:
            raise RuntimeError("replayed tool result lacks a proof resolver or owner")
        async with asyncio.timeout(TOOL_RESULT_PROOF_ATTEMPT_TIMEOUT_SECONDS):
            snapshots = await resolver((reference,))
        if not isinstance(snapshots, tuple) or len(snapshots) != 1:
            raise ValueError("replayed tool result proof is missing or ambiguous")
        snapshot = snapshots[0]
        if (
            not isinstance(snapshot, ToolResultSnapshot)
            or ToolResultProofRef.from_snapshot(snapshot) != reference
            or snapshot.user_id != user_id
            or snapshot.session_id != session_id
            or snapshot.tool_name != tool_name
            or snapshot.payload_hash
            != tool_result_payload_hash(tool_name=tool_name, payload=output)
        ):
            raise ValueError("replayed tool result proof does not match its output")
        return ToolResultProofPersistenceResult(status="available", attempts=1)
    except Exception as exc:
        return ToolResultProofPersistenceResult(
            status="missing", attempts=1, last_error_type=type(exc).__name__
        )


def _materialize_attributed_output(
    *,
    attribution_run: AttributionRun,
    call_id: str,
    tool_name: str,
    output: dict[str, Any],
    drafts: tuple[EvidenceDraft | EvidenceReference, ...],
) -> dict[str, Any]:
    """Materialize and validate one result in the run's sole transaction."""

    with attribution_run.transaction():
        handles = attribution_run.ingest_tool_result(
            call_id=call_id,
            tool_name=tool_name,
            drafts=drafts,
        )
        materialized: list[dict[str, Any]] = []
        for handle, draft in zip(handles, drafts, strict=True):
            item = attribution_run.evidence_for_id(handle.evidence_id)
            # The run has already constructed these typed records. Wrapping
            # them with validation reruns EvidenceItem's presentation validator
            # for every field; this boundary only serializes owned records.
            model_visible = MaterializedToolEvidence.model_construct(
                model_ref=handle.model_reference,
                locator=draft.locator if draft.locator != item.locator else None,
                handle=handle,
                item=item,
            ).model_dump(
                mode="json",
                exclude={"locator"} if draft.locator == item.locator else set(),
            )
            materialized.append(model_visible)

        enriched = dict(output)
        enriched["evidence"] = materialized
        raw_artifacts = enriched.get("_artifacts")
        if isinstance(raw_artifacts, list):
            current_source_ids = attribution_run.source_ids_for_evidence(
                handle.evidence_id for handle in handles
            )
            available_source_ids = attribution_run.source_ids
            linked_artifacts: list[Any] = []
            for raw_artifact in raw_artifacts:
                if not isinstance(raw_artifact, dict):
                    linked_artifacts.append(raw_artifact)
                    continue
                supplied = raw_artifact.get("source_ids", [])
                if not isinstance(supplied, list) or not all(
                    isinstance(item, str) for item in supplied
                ):
                    raise ValueError("artifact source_ids must be a string list")
                unknown = set(supplied) - available_source_ids
                if unknown:
                    raise ValueError(
                        "artifact references unknown attribution sources: "
                        + ", ".join(sorted(unknown))
                    )
                artifact = dict(raw_artifact)
                artifact["source_ids"] = sorted({*supplied, *current_source_ids})
                linked_artifacts.append(artifact)
            enriched["_artifacts"] = linked_artifacts

        return enriched


def _validation_error_path(
    location: tuple[Any, ...],
    *,
    arguments: dict[str, Any] | None,
) -> str:
    segments: list[Any] = []
    if arguments is None:
        return render_json_path(location)
    current: Any = arguments
    for index, segment in enumerate(location):
        is_last = index == len(location) - 1
        if (isinstance(current, dict) and segment in current) or (
            isinstance(current, (list, tuple))
            and isinstance(segment, int)
            and 0 <= segment < len(current)
        ):
            segments.append(segment)
            current = current[segment]
        elif is_last:
            # Missing fields are not present in the original arguments but
            # still own the final path segment.
            segments.append(segment)
        # Other segments are Pydantic model/union labels, not authored fields.
    return render_json_path(segments)


def _validation_issues(
    exc: ValidationError,
    *,
    arguments: dict[str, Any] | None,
    path_prefix: tuple[str, ...] = (),
) -> list[dict[str, str]]:
    return [
        {
            "path": render_json_path((*path_prefix, *issue.get("loc", ())))
            if path_prefix
            else _validation_error_path(
                tuple(issue.get("loc") or ()),
                arguments=arguments,
            ),
            "code": str(issue.get("type") or "validation_error"),
            "message": str(issue["msg"]),
        }
        for issue in exc.errors(
            include_url=False,
            include_context=False,
            include_input=False,
        )
    ]


def _tool_failure_outcome(
    tool_name: str,
    exc: Exception,
    *,
    execution_mode: ExecutionMode,
    arguments: dict[str, Any] | None = None,
) -> ToolOutcome:
    if isinstance(exc, ToolPermissionPreparationError):
        return ToolOutcome.preparation_failed(tool_name=tool_name, error=exc)
    if isinstance(exc, ToolInputRepairError):
        logger.info(
            "tool_semantic_input_rejected",
            tool_name=tool_name,
            error_type=type(exc).__name__,
        )
        return ToolOutcome.input_rejected(
            tool_name=tool_name,
            summary=exc.summary,
            details={"error_type": "tool_semantic_input", **exc.details},
        )
    if isinstance(exc, ToolOutputContractError):
        logger.warning(
            "tool_output_contract_validation_failed",
            tool_name=tool_name,
            error_stage=exc.stage,
            cause_type=exc.cause_type,
        )
        return ToolOutcome.output_rejected(
            tool_name=tool_name,
            stage=exc.stage,
            cause_type=exc.cause_type,
            execution_mode=execution_mode,
        )
    if isinstance(exc, ToolInputContractError):
        if not isinstance(exc.cause, ValidationError):
            raise TypeError("ToolInputContractError requires a ValidationError cause")
        issues = _validation_issues(
            exc.cause, arguments=arguments, path_prefix=exc.path_prefix
        )
        first_issue = issues[0]
        logger.info(
            "tool_contract_validation_failed",
            tool_name=tool_name,
            error_count=exc.cause.error_count(),
            validation_path=first_issue["path"],
            validation_keyword=first_issue["code"],
            validation_issues=issues,
            schema=exc.cause.title,
        )
        return ToolOutcome.input_rejected(
            tool_name=tool_name,
            summary=(
                f"Tool '{tool_name}' needs corrected input: "
                + "; ".join(f"{issue['path']}: {issue['message']}" for issue in issues)
                + ". Use known information from the conversation; ask the user for "
                "missing facts before calling again."
            ),
            details={
                "error_type": "tool_contract_validation",
                "validation_path": first_issue["path"],
                "validation_keyword": first_issue["code"],
                "validation_issues": issues,
                "schema": exc.cause.title,
            },
        )
    if isinstance(exc, ValidationError):
        issues = _validation_issues(exc, arguments=None)
        logger.info(
            "tool_handler_contract_validation_failed",
            tool_name=tool_name,
            error_count=exc.error_count(),
            validation_issues=issues,
        )
        return ToolOutcome.handler_failed(
            tool_name=tool_name,
            error_type=type(exc).__name__,
            execution_mode=execution_mode,
            error_code="tool_internal_contract_invalid",
            diagnostic_exception=exc,
            summary=(
                f"Tool '{tool_name}' encountered an internal contract failure. "
                "Do not retry with different arguments; report this tool as "
                "temporarily unavailable."
            ),
        )
    if isinstance(exc, ToolDependencyUnavailableError):
        return ToolOutcome.dependency_unavailable(
            tool_name=tool_name,
            error_type=type(exc).__name__,
            error_code=exc.error_code,
            execution_mode=execution_mode,
        )
    logger.info(
        "tool_handler_failed",
        tool_name=tool_name,
        error_type=type(exc).__name__,
        error_message=str(exc)[:500],
    )
    mission_conflict = financial_mission_conflict_outcome(
        tool_name=tool_name,
        exc=exc,
        arguments=arguments,
    )
    if mission_conflict is not None:
        return mission_conflict
    if isinstance(exc, ValueError):
        return ToolOutcome.handler_failed(
            tool_name=tool_name,
            error_type=type(exc).__name__,
            execution_mode=execution_mode,
            error_code="tool_domain_rejection",
            summary=f"{tool_name} rejected the request: {exc}",
            diagnostic_exception=exc,
        )
    return ToolOutcome.handler_failed(
        tool_name=tool_name,
        error_type=type(exc).__name__,
        execution_mode=execution_mode,
        diagnostic_exception=exc,
    )


async def publish_tool_result(
    *,
    tool_name,
    call_id,
    arguments,
    payload,
    evidence,
    attribution_run,
    snapshot_user_id,
    snapshot_ledger_id,
    source_snapshot_sink,
    source_snapshot_tasks=None,
    snapshot=None,
):
    materialized = materialize_tool_evidence(
        tool_name,
        payload,
        evidence,
        evidence_id_for_source=attribution_run.evidence_id_for_source,
    )
    if snapshot is None:
        snapshot = ToolResultSnapshot.from_content(
            interaction_id=attribution_run.run_id,
            user_id=snapshot_user_id,
            session_id=attribution_run.session_id,
            run_id=attribution_run.run_id,
            call_id=call_id,
            arguments=arguments,
            content=materialized.source,
            ledger_id=snapshot_ledger_id,
        )
        persisted = await _schedule_source_snapshot_persistence(
            snapshot=snapshot,
            sink=source_snapshot_sink,
            registry=source_snapshot_tasks,
        )
        if persisted.status == "missing":
            raise ToolOutputContractError(
                tool_name,
                stage="proof_persistence",
                cause=RuntimeError("native result proof persistence returned missing"),
            )
    elif source_snapshot_tasks is not None:
        restored = asyncio.get_running_loop().create_future()
        restored.set_result(
            ToolResultProofPersistenceResult(status="available", attempts=0)
        )
        source_snapshot_tasks[call_id] = restored
    handles = attribution_run.ingest_tool_result(
        call_id=call_id, tool_name=tool_name, drafts=materialized.drafts
    )
    return ToolResultPublication(
        proof=ToolResultProofRef.from_snapshot(snapshot),
        handles={
            draft.locator: handle
            for draft, handle in zip(materialized.drafts, handles, strict=True)
        },
    )


def build_runtime_tool_handlers(
    *,
    custom_tool_handlers: Mapping[str, ToolHandler],
    attribution_run: AttributionRun,
    tool_defs: tuple[ToolDef, ...],
    intent_store: DurableIntentCheckpointStore | None = None,
    intent_actor_id: str | None = None,
    intent_user_id: str | None = None,
    intent_session_id: str | None = None,
    intent_run_id: str | None = None,
    intent_lease_id: str | None = None,
    source_snapshot_sink: ToolResultSnapshotSink | None = None,
    source_snapshot_tasks: ToolResultProofTaskRegistry | None = None,
    source_snapshot_resolver: ToolSourceSnapshotResolver | None = None,
    snapshot_user_id: str | None = None,
    snapshot_ledger_id: str | None = None,
    tool_snapshot_id: str | None = None,
    unlimited: bool = False,
    auto_approval_grant: str | None = None,
    registry: ToolRegistry | None = None,
    request_ctx: ToolPoolRequest | None = None,
) -> Mapping[str, RuntimeToolHandler]:
    """Bind raw tool handlers to one run's canonical evidence ledger.

    The execution adapter must pass the provider ``call_id`` as a keyword for
    its event envelope.  When the durable journal recognizes a semantic retry,
    evidence and persistence stay bound to the journal's canonical call ID.
    """

    internal_wrapped: dict[str, _InternalRuntimeToolHandler] = {}
    read_flights: dict[str, _ReadFlight] = {}
    query_session = QuerySession(on_invalidate=read_flights.clear)
    if registry is not None:
        # The immutable registry already validated names and owns these indexes.
        # Requiring its exact handler mapping prevents a lazy view from masking
        # a replacement handler behind a legitimate capability identity.
        if custom_tool_handlers is not registry.handlers:
            raise ToolRuntimeFatalError(
                "registry-bound handlers require the canonical mapping"
            )
        registry.validate_contracts()
        defs_by_name = registry.definitions_by_name
        required_snapshot_tools = registry.required_snapshot_names
    else:
        custom_tool_handlers = MappingProxyType(dict(custom_tool_handlers))
        definitions: dict[str, ToolDef] = {}
        for tool_def in tool_defs:
            for name in (tool_def.name, *tool_def.semantics.aliases):
                existing = definitions.get(name)
                if existing is not None and existing is not tool_def:
                    raise ToolRuntimeFatalError(
                        f"duplicate ToolDef binding for {name!r}"
                    )
                definitions[name] = tool_def
        defs_by_name = definitions
        missing_definitions = sorted(set(custom_tool_handlers) - set(defs_by_name))
        if missing_definitions:
            raise ToolRuntimeFatalError(
                "runtime tool handlers have missing ToolDef bindings: "
                + ", ".join(missing_definitions)
            )
        required_snapshot_tools = sorted(
            name
            for name in custom_tool_handlers
            if defs_by_name[name].results.snapshot_policy
            is ToolResultSnapshotPolicy.REQUIRED
        )
    if required_snapshot_tools and (
        source_snapshot_sink is None or not snapshot_user_id
    ):
        raise ToolRuntimeFatalError(
            "required tool result snapshots need an owned persistence boundary: "
            + ", ".join(required_snapshot_tools)
        )

    def bind_handler(tool_name: str, handler: ToolHandler) -> ToolHandler:
        from vestry.orchestrator.tool_search import CapabilitySearchHandler

        origin = handler
        if isinstance(handler, CapabilitySearchHandler):
            handler = handler.for_request(request_ctx or ToolPoolRequest())

        async def _wrapped(
            arguments: dict[str, Any],
            *,
            call_id: str,
            _name: str = tool_name,
            _handler: ToolHandler = handler,
            _singleflight: bool = True,
            _provider_turn: int | None = None,
            _execution_mode: ExecutionMode | None = None,
            _attempt: DurableToolExecutionAttempt | None = None,
        ) -> ToolOutcome:
            if not call_id.strip():
                raise ToolRuntimeFatalError(
                    "runtime tool handler requires a non-empty call_id"
                )
            tool_def = defs_by_name[_name]
            execution_mode = (
                tool_def.execution_mode if _execution_mode is None else _execution_mode
            )
            completion_resolver = tool_def.results.automation_completion_resolver
            if completion_resolver is not None:
                runtime_state = get_active_tool_runtime_state()
                if runtime_state is None:
                    raise ToolRuntimeFatalError(
                        "Automation completion requires active tool state"
                    )
                try:
                    runtime_state.assert_automation_finalization_can_be_submitted()
                except ValueError as exc:
                    return _tool_failure_outcome(
                        _name,
                        exc,
                        execution_mode=execution_mode,
                        arguments=arguments,
                    )
            provider_turn = (
                get_active_tool_provider_turn()
                if _provider_turn is None
                else _provider_turn
            )
            journal_enabled = bool(
                intent_store is not None
                and intent_user_id
                and intent_session_id
                and intent_run_id
                and intent_lease_id
            )
            try:
                attempt = _attempt or DurableToolExecutionAttempt.create(
                    provider_call_id=call_id,
                    provider_turn=provider_turn,
                    tool_name=_name,
                    arguments=arguments,
                    execution_mode=execution_mode,
                    interrupt_behavior=tool_def.semantics.interrupt_behavior,
                    logical_identity=tool_def.resolve_logical_identity(arguments),
                )
            except Exception as exc:
                raise ToolRuntimeFatalError(
                    f"{_name} could not prepare a stable execution identity"
                ) from exc
            if journal_enabled and _attempt is None:
                assert intent_store is not None
                await intent_store.admit_tool_execution_attempt(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    attempt=attempt,
                )
            if execution_mode is ExecutionMode.READ and _singleflight:
                # A provider retry may use a fresh call ID for the same read.
                # The run-owned task is the execution identity; every waiter
                # still returns through its own provider call/event envelope.
                semantic_key = attempt.semantic_key
                flight = read_flights.get(semantic_key)
                if flight is None:
                    task = asyncio.create_task(
                        internal_wrapped[_name](
                            arguments,
                            call_id=call_id,
                            _singleflight=False,
                            _provider_turn=provider_turn,
                            _execution_mode=ExecutionMode.READ,
                            _attempt=attempt,
                        ),
                        name=f"vestry-read:{_name}:{provider_turn}",
                    )
                    task.add_done_callback(_observe_flight_completion)
                    flight = _ReadFlight(
                        task=task,
                        leader_attempt_id=(
                            attempt.attempt_id if attempt is not None else None
                        ),
                    )
                    read_flights[semantic_key] = flight
                elif journal_enabled:
                    assert intent_store is not None
                    assert attempt is not None
                    await intent_store.record_tool_execution_stage(
                        user_id=intent_user_id or "",
                        session_id=intent_session_id or "",
                        run_id=intent_run_id or "",
                        lease_id=intent_lease_id or "",
                        attempt=attempt,
                        stage="deduplicated",
                        related_attempt_id=flight.leader_attempt_id,
                    )
                flight.waiters += 1
                try:
                    shared_outcome = await asyncio.shield(flight.task)
                finally:
                    flight.waiters -= 1
                    if flight.task.cancelled():
                        read_flights.pop(semantic_key, None)
                    elif flight.waiters == 0 and not flight.task.done():
                        flight.task.cancel()
                        read_flights.pop(semantic_key, None)
                return shared_outcome
            decision = None
            if journal_enabled:
                assert intent_store is not None
                assert attempt is not None
                decision = await intent_store.begin_tool_execution(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    attempt=attempt,
                )
            journal_call_id = (
                decision.journal_call_id if decision is not None else call_id
            )
            invocation_context = ToolInvocationContext(
                actor_id=intent_actor_id,
                user_id=intent_user_id,
                session_id=intent_session_id or attribution_run.session_id,
                run_id=intent_run_id or attribution_run.run_id,
                canonical_call_id=journal_call_id,
                provider_call_id=call_id,
                provider_turn=provider_turn,
                tool_ref=tool_def.tool_ref,
                tool_snapshot_id=tool_snapshot_id,
                ledger_id=snapshot_ledger_id,
                unlimited=unlimited,
                auto_approval_grant=auto_approval_grant,
            )

            def result_context():
                return ToolRuntimePreparationContext(
                    attribution_run=attribution_run,
                    evidence_resolver=EvidenceAuthoringResolver.from_snapshot(
                        attribution_run.freeze()
                    ),
                    invocation=invocation_context,
                    source_snapshot_resolver=source_snapshot_resolver,
                    publish_result=partial(
                        publish_tool_result,
                        attribution_run=attribution_run,
                        snapshot_user_id=snapshot_user_id,
                        snapshot_ledger_id=snapshot_ledger_id,
                        source_snapshot_sink=source_snapshot_sink,
                        source_snapshot_tasks=source_snapshot_tasks,
                    ),
                )

            executed_now = False
            source_snapshot_arguments = dict(arguments)
            handler_started = False
            if decision is not None and decision.action == "uncertain":
                outcome = ToolOutcome.execution_uncertain(tool_name=_name)
            elif decision is not None and decision.action == "replay":
                outcome = ToolOutcome.from_durable_payload(decision.output)
            else:
                executed_now = True
                try:
                    preparation_context = result_context()
                    invocation_token = set_active_tool_invocation_context(
                        invocation_context
                    )
                    try:
                        preparer = tool_def.runtime.prepare_arguments
                        prepared = (
                            preparer(dict(arguments), preparation_context)
                            if preparer is not None
                            else PreparedToolArguments.passthrough(arguments)
                        )
                        if inspect.isawaitable(prepared):
                            prepared = await prepared
                        if not isinstance(prepared, PreparedToolArguments):
                            raise TypeError(
                                "tool runtime argument preparer must return "
                                "PreparedToolArguments"
                            )
                        source_snapshot_arguments = dict(prepared.snapshot_arguments)
                        if prepared.input_proof_refs:
                            source_snapshot_arguments["_input_proof_refs"] = list(
                                prepared.input_proof_refs
                            )
                        if journal_enabled:
                            assert intent_store is not None
                            await intent_store.record_tool_execution_stage(
                                user_id=intent_user_id or "",
                                session_id=intent_session_id or "",
                                run_id=intent_run_id or "",
                                lease_id=intent_lease_id or "",
                                attempt=attempt,
                                stage="physical_started",
                                journal_call_id=journal_call_id,
                            )
                        from vestry.ledger.business_date import (
                            get_actor_timezone,
                            ledger_business_date,
                        )
                        from vestry.ledger.tenancy import get_ledger_owner_user_id

                        scope = (
                            invocation_context.actor_id,
                            get_ledger_owner_user_id(),
                            invocation_context.ledger_id,
                            ledger_business_date().isoformat(),
                            get_actor_timezone(),
                        )
                        handler_started = True
                        with (
                            query_session_scope(query_session, scope),
                            writing_scope()
                            if execution_mode is ExecutionMode.EXTERNAL_WRITE
                            else nullcontext(),
                        ):
                            handler_output = await _handler(
                                dict(prepared.handler_arguments)
                            )
                    finally:
                        reset_active_tool_invocation_context(invocation_token)
                    reported_outcome = (
                        ToolOutcome.from_handler_output(
                            tool_name=_name,
                            output=handler_output,
                            execution_mode=execution_mode,
                        )
                        if isinstance(handler_output, ToolOutcome)
                        else None
                    )
                    raw_output = (
                        reported_outcome.canonical_payload()
                        if reported_outcome is not None
                        else handler_output
                    )
                    if reported_outcome is not None and raw_output is None:
                        outcome = reported_outcome
                    else:
                        raw_output = to_jsonable_python(
                            raw_output,
                            temporal_mode="iso8601",
                            timedelta_mode="iso8601",
                        )
                        if not isinstance(raw_output, dict):
                            raw_output = {"value": raw_output}
                        if "evidence" in raw_output:
                            raise ToolOutputContractError(
                                _name,
                                stage="evidence_validation",
                                cause=ValueError(
                                    "producer-authored evidence is forbidden; "
                                    "ToolDef owns evidence"
                                ),
                            )
                        if "facts" in raw_output:
                            raise ToolOutputContractError(
                                _name,
                                stage="evidence_validation",
                                cause=ValueError(
                                    "legacy 'facts' are not valid typed evidence"
                                ),
                            )
                        if tool_def.results.validate_output is not None:
                            try:
                                validated_output = tool_def.results.validate_output(
                                    raw_output
                                )
                            except Exception as exc:
                                raise ToolOutputContractError(
                                    _name,
                                    stage="output_validation",
                                    cause=exc,
                                ) from exc
                            if validated_output is not None:
                                if isinstance(validated_output, BaseModel):
                                    validated_output = validated_output.model_dump(
                                        mode="json"
                                    )
                                if not isinstance(validated_output, dict):
                                    raise ToolOutputContractError(
                                        _name,
                                        stage="output_validation",
                                        cause=TypeError(
                                            "tool output validator must return "
                                            "an object"
                                        ),
                                    )
                                raw_output = validated_output
                        outcome = (
                            ToolOutcome.from_handler_output(
                                tool_name=_name,
                                output=raw_output,
                                execution_mode=execution_mode,
                            )
                            if reported_outcome is None
                            else reported_outcome.with_canonical_output(raw_output)
                        )
                except asyncio.CancelledError:
                    if journal_enabled:
                        assert intent_store is not None
                        assert attempt is not None
                        await intent_store.record_tool_execution_stage(
                            user_id=intent_user_id or "",
                            session_id=intent_session_id or "",
                            run_id=intent_run_id or "",
                            lease_id=intent_lease_id or "",
                            attempt=attempt,
                            stage="physical_cancelled",
                            journal_call_id=journal_call_id,
                            outcome="cancelled",
                        )
                    raise
                except (
                    ToolDependencyUnavailableError,
                    ToolInputContractError,
                    ToolInputRepairError,
                ) as exc:
                    outcome = _tool_failure_outcome(
                        _name,
                        exc,
                        execution_mode=execution_mode,
                        arguments=arguments,
                    )
                except Exception as exc:
                    if not handler_started:
                        failure = ToolRuntimeFatalError(
                            f"{_name} runtime argument preparation violated its "
                            "owned contract"
                        )
                        if journal_enabled:
                            assert intent_store is not None
                            rejected = ToolOutcome(
                                tool_name=_name,
                                kind=ToolOutcomeKind.BLOCKED,
                                execution_state=ToolHandlerExecutionState.NOT_STARTED,
                                side_effect_state=ToolSideEffectState.NONE,
                                response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
                                summary=str(failure),
                                error_code="tool_preparation_failed",
                                internal_error_type=type(exc).__name__,
                            )
                            await intent_store.complete_tool_execution(
                                user_id=intent_user_id or "",
                                session_id=intent_session_id or "",
                                run_id=intent_run_id or "",
                                lease_id=intent_lease_id or "",
                                attempt=attempt,
                                journal_call_id=journal_call_id,
                                output=rejected.to_durable_payload(),
                                source_revision=None,
                                outcome="error",
                            )
                        raise failure from exc
                    if isinstance(exc, ToolRuntimeFatalError):
                        if journal_enabled:
                            assert intent_store is not None
                            await intent_store.record_tool_execution_stage(
                                user_id=intent_user_id or "",
                                session_id=intent_session_id or "",
                                run_id=intent_run_id or "",
                                lease_id=intent_lease_id or "",
                                attempt=attempt,
                                stage="physical_failed",
                                journal_call_id=journal_call_id,
                                outcome=type(exc).__name__,
                            )
                        raise
                    outcome = _tool_failure_outcome(
                        _name,
                        exc,
                        execution_mode=execution_mode,
                        arguments=arguments,
                    )
                except BaseException as exc:
                    if journal_enabled:
                        assert intent_store is not None
                        assert attempt is not None
                        await intent_store.record_tool_execution_stage(
                            user_id=intent_user_id or "",
                            session_id=intent_session_id or "",
                            run_id=intent_run_id or "",
                            lease_id=intent_lease_id or "",
                            attempt=attempt,
                            stage="physical_failed",
                            journal_call_id=journal_call_id,
                            outcome=exc.__class__.__name__,
                        )
                    raise

            output = outcome.canonical_payload()
            materialized = None

            if output is not None and tool_def.evidence.extractors:
                assert isinstance(output, dict)
                try:
                    materialized = materialize_tool_evidence(
                        _name,
                        output,
                        tool_def.evidence,
                        evidence_id_for_source=attribution_run.evidence_id_for_source,
                    )
                    output = materialized.output
                except Exception as exc:
                    outcome = _tool_failure_outcome(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="evidence_attachment",
                            cause=exc,
                        ),
                        execution_mode=execution_mode,
                    )
                    output = None

            raw_evidence = output.get("evidence") if isinstance(output, dict) else None
            drafts = materialized.drafts if materialized is not None else ()

            source_snapshot: ToolResultSnapshot | None = None
            snapshot_policy = tool_def.results.snapshot_policy
            snapshot_required = snapshot_policy is ToolResultSnapshotPolicy.REQUIRED
            should_capture_snapshot = executed_now and (
                snapshot_required
                or (
                    snapshot_policy is ToolResultSnapshotPolicy.WHEN_EVIDENCE
                    and raw_evidence is not None
                )
            )
            if output is not None and should_capture_snapshot:
                assert isinstance(output, dict)
                try:
                    if not snapshot_user_id or not attribution_run.session_id:
                        if snapshot_required:
                            raise RuntimeError(
                                "required tool result snapshot lacks run identity"
                            )
                    elif snapshot_required and source_snapshot_sink is None:
                        raise RuntimeError(
                            "required tool result snapshot lacks a persistence sink"
                        )
                    else:
                        source_snapshot = ToolResultSnapshot.from_content(
                            interaction_id=attribution_run.run_id,
                            user_id=snapshot_user_id,
                            session_id=attribution_run.session_id,
                            run_id=attribution_run.run_id,
                            call_id=journal_call_id,
                            arguments=source_snapshot_arguments,
                            content=(
                                materialized.source
                                if materialized is not None
                                else ToolResultContent.capture(_name, output)
                            ),
                            ledger_id=snapshot_ledger_id,
                        )
                except Exception as exc:
                    outcome = _tool_failure_outcome(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="proof_capture",
                            cause=exc,
                        ),
                        execution_mode=execution_mode,
                    )
                    output = None

            proof_task = None
            if (
                output is not None
                and not executed_now
                and (
                    snapshot_required
                    or (
                        snapshot_policy is ToolResultSnapshotPolicy.WHEN_EVIDENCE
                        and raw_evidence is not None
                    )
                )
            ):
                assert isinstance(output, dict)
                proof_task = asyncio.create_task(
                    _resolve_replayed_proof(
                        reference=ToolResultProofRef(
                            run_id=attribution_run.run_id, call_id=journal_call_id
                        ),
                        resolver=source_snapshot_resolver,
                        user_id=snapshot_user_id,
                        session_id=attribution_run.session_id,
                        tool_name=_name,
                        output=output,
                    ),
                    name=f"vestry-tool-proof:{attribution_run.run_id}:{journal_call_id}",
                )
                proof_task.add_done_callback(_observe_proof_completion)
                if source_snapshot_tasks is not None:
                    source_snapshot_tasks[journal_call_id] = proof_task
            elif (
                output is not None
                and source_snapshot is not None
                and source_snapshot_sink is not None
                and snapshot_required
            ):
                proof_task = _schedule_source_snapshot_persistence(
                    snapshot=source_snapshot,
                    sink=source_snapshot_sink,
                    registry=source_snapshot_tasks,
                )
            if proof_task is not None and snapshot_required:
                proof_result = await proof_task
                if proof_result.status == "missing":
                    outcome = _tool_failure_outcome(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="proof_persistence",
                            cause=RuntimeError(
                                "tool result snapshot persistence returned missing"
                            ),
                        ),
                        execution_mode=execution_mode,
                    )
                    output = None

            if (
                output is not None
                and not executed_now
                and tool_def.results.restore_output is not None
            ):
                await tool_def.results.restore_output(output, result_context())

            durable_outcome = outcome
            if output is not None and raw_evidence is not None:
                assert isinstance(output, dict)
                try:
                    output = _materialize_attributed_output(
                        attribution_run=attribution_run,
                        call_id=journal_call_id,
                        tool_name=_name,
                        output=output,
                        drafts=drafts,
                    )
                    outcome = outcome.with_canonical_output(output)
                except Exception as exc:
                    outcome = _tool_failure_outcome(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="evidence_materialization",
                            cause=exc,
                        ),
                        execution_mode=execution_mode,
                    )
                    durable_outcome = outcome
                    output = None

            if (
                output is not None
                and source_snapshot is not None
                and source_snapshot_sink is not None
                and not snapshot_required
            ):
                _schedule_source_snapshot_persistence(
                    snapshot=source_snapshot,
                    sink=source_snapshot_sink,
                    registry=source_snapshot_tasks,
                )
            # Durable success belongs after canonical output validation,
            # evidence materialization, and artifact binding. Required proofs
            # are awaited; optional proofs use the same run-owned task registry.
            # Store the producer result. Replay extracts evidence from that
            # source; draft and run-local handle copies are unnecessary.
            if journal_enabled and executed_now:
                assert intent_store is not None
                assert attempt is not None
                source_revision = (
                    (
                        materialized.source.source_revision
                        if materialized is not None
                        else source_revision_for_tool_result(
                            tool_name=_name,
                            payload=durable_outcome.canonical_payload(),
                        )
                    )
                    if durable_outcome.has_canonical_output
                    else None
                )
                await intent_store.complete_tool_execution(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    attempt=attempt,
                    journal_call_id=journal_call_id,
                    output=durable_outcome.to_durable_payload(),
                    source_revision=source_revision,
                    outcome=durable_outcome.event_status,
                )

            resolver = completion_resolver
            if outcome.succeeded and resolver is not None:
                assert isinstance(output, dict)
                try:
                    runtime_state = get_active_tool_runtime_state()
                    if runtime_state is None:
                        raise RuntimeError(
                            "Automation completion requires active tool state"
                        )
                    completion = resolver(dict(output))
                    if inspect.isawaitable(completion):
                        completion = await completion
                    if completion is not None:
                        draft = AutomationFinalizationDraft.model_validate(completion)
                        runtime_state.record_automation_finalization(draft)
                except Exception as exc:
                    outcome = _tool_failure_outcome(
                        _name,
                        exc,
                        execution_mode=execution_mode,
                        arguments=arguments,
                    )

            return outcome

        runtime_wrapper = mark_runtime_tool_handler_wrapper(
            _wrapped,
            origin=origin,
        )
        internal_wrapped[tool_name] = runtime_wrapper
        return runtime_wrapper

    return LazyToolHandlerBindings(custom_tool_handlers, bind_handler)


__all__ = [
    "RuntimeToolHandler",
    "ToolResultProofTaskRegistry",
    "ToolResultSnapshotSink",
    "build_runtime_tool_handlers",
]
