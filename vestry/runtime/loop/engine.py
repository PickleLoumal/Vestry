"""Turn-owned Vestry execution loop.

The loop is intentionally framework-free.  One run owns one provider snapshot,
one event emitter, one retrieval snapshot, and one model/tool loop.  Services
may publish progress through the emitter, but they cannot stamp or reorder the
public event envelope.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import ExitStack
from dataclasses import dataclass, replace
from typing import Any

import sentry_sdk

from vestry.attribution.evaluation import (
    ShadowEvaluationInput,
    ShadowEvaluationRunner,
)
from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.sentry_telemetry import runtime_trace
from vestry.logging import get_logger
from vestry.memories.citations import cited_memories
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    ArtifactEvent,
    ProviderAttemptSummary,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    RuntimeStreamEvent,
    VerificationEvent,
    WorkActivityEvent,
    merge_artifact_payloads,
)
from vestry.runtime.durable_intent import DurableIntentLeaseLost
from vestry.runtime.json_types import thaw_json_object
from vestry.runtime.loop.admission import plan_turn
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import (
    PendingTurnInputSource,
    TurnExecutionContext,
    TurnOutcome,
    TurnRequest,
    TurnStatus,
    VestryLoopServices,
)
from vestry.runtime.online_session import OnlineSessionRequired
from vestry.runtime.providers.base import ProviderRegistry
from vestry.runtime.providers.contracts import ResolvedProvider
from vestry.runtime.run_usage import run_usage_registry

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class TurnStreamUpdate:
    """A streamed event batch or the immutable terminal turn outcome."""

    events: tuple[RuntimeStreamEvent, ...] = ()
    result: TurnOutcome | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "events", tuple(self.events))


@dataclass(slots=True)
class TurnRun:
    """Cancellable owner for one live loop task and its FIFO event stream."""

    emitter: RunEventEmitter
    _task: asyncio.Task[TurnOutcome]

    async def events(self) -> AsyncIterator[RuntimeStreamEvent]:
        async for event in self.emitter.stream():
            yield event

    async def result(self) -> TurnOutcome:
        outcome = await self._task
        # The turn records cancellation as a terminal outcome. That must not
        # swallow cancellation of its caller (shutdown, timeout, task group).
        # Cancelling only this run still returns the recorded outcome.
        caller = asyncio.current_task()
        if caller is not None and caller.cancelling():
            raise asyncio.CancelledError
        return outcome

    def cancel(self) -> None:
        self._task.cancel()

    @property
    def done(self) -> bool:
        return self._task.done()


class VestryLoop:
    """Execute one immutable turn through admission, retrieval, tools and proof.

    The shape follows the session-task model used by Codex: a run is a
    cancellable task, all producers share an immutable step context, and the
    event emitter is the only public ordering authority.  The model/tool loop
    remains dynamic; retrieval is skipped only for a fail-closed direct route.
    """

    def __init__(
        self,
        *,
        services: VestryLoopServices,
        provider_registry: ProviderRegistry,
        shadow_evaluation_runner: ShadowEvaluationRunner | None = None,
    ) -> None:
        self._services = services
        self._provider_registry = provider_registry
        self._shadow_evaluation_runner = shadow_evaluation_runner
        self._shadow_tasks: set[asyncio.Task[Any]] = set()
        self._lifecycle_lock = asyncio.Lock()
        self._closing = False
        self._closed = False

    def start(
        self,
        request: TurnRequest,
        *,
        start_sequence: int = 0,
        emitter: RunEventEmitter | None = None,
        emit_started: bool = True,
        pending_input_source: PendingTurnInputSource | None = None,
    ) -> TurnRun:
        owned_emitter = emitter or RunEventEmitter(
            run_id=request.run_id,
            start_sequence=start_sequence,
        )
        if owned_emitter.run_id != request.run_id:
            raise ValueError("TurnRequest and RunEventEmitter run ids must match")
        task = asyncio.create_task(
            self.execute(
                request,
                emitter=owned_emitter,
                emit_started=emit_started,
                pending_input_source=pending_input_source,
            ),
            name=f"vestry-turn-{request.run_id}",
        )
        return TurnRun(emitter=owned_emitter, _task=task)

    async def invoke(
        self,
        request: TurnRequest,
        *,
        start_sequence: int = 0,
        pending_input_source: PendingTurnInputSource | None = None,
    ) -> TurnOutcome:
        return await self.start(
            request,
            start_sequence=start_sequence,
            pending_input_source=pending_input_source,
        ).result()

    async def stream(
        self,
        request: TurnRequest,
        *,
        start_sequence: int = 0,
        pending_input_source: PendingTurnInputSource | None = None,
    ) -> AsyncIterator[TurnStreamUpdate]:
        run = self.start(
            request,
            start_sequence=start_sequence,
            pending_input_source=pending_input_source,
        )
        try:
            async for event in run.events():
                yield TurnStreamUpdate(events=(event,))
            yield TurnStreamUpdate(result=await run.result())
        finally:
            if not run.done:
                run.cancel()
                await asyncio.gather(run.result(), return_exceptions=True)

    async def execute(
        self,
        request: TurnRequest,
        *,
        emitter: RunEventEmitter,
        emit_started: bool,
        pending_input_source: PendingTurnInputSource | None = None,
    ) -> TurnOutcome:
        async with runtime_trace(request) as span:
            outcome = await self._execute(
                request,
                emitter=emitter,
                emit_started=emit_started,
                pending_input_source=pending_input_source,
            )
            code = outcome.error.code if outcome.error else None
            span.set_status(
                "ok"
                if outcome.status is TurnStatus.COMPLETED
                else "cancelled"
                if code == "TURN_CANCELLED" or outcome.status is TurnStatus.INTERRUPTED
                else "internal_error"
            )
            span.set_data("runtime.status", outcome.status.value)
            if code:
                span.set_data("error_code", code)
                span.set_data("error.type", code)
            logger.info(
                "runtime_finished",
                run_id=request.run_id,
                session_id=request.session_id,
                status=outcome.status.value,
                error_code=code,
            )
            return outcome

    async def _execute(
        self,
        request: TurnRequest,
        *,
        emitter: RunEventEmitter,
        emit_started: bool,
        pending_input_source: PendingTurnInputSource | None = None,
    ) -> TurnOutcome:
        """Run the admitted request using an existing single-owner emitter.

        A coordinator may emit admission/preparation events first and then pass
        the same emitter here with ``emit_started=False``.  No event is copied
        or restamped at that boundary.
        """

        if emitter.run_id != request.run_id:
            raise ValueError("TurnRequest and RunEventEmitter run ids must match")

        started_at = time.perf_counter()
        provider: ResolvedProvider | None = None
        stage = "provider_resolution"
        checking_started_at: float | None = None
        checking_finished = False
        activity_id_checking = TurnContextSnapshot.from_turn_request(
            request
        ).work_activity_item_id("checking_evidence")

        def start_evidence_checking() -> None:
            nonlocal checking_started_at
            if checking_started_at is not None:
                return
            checking_started_at = time.perf_counter()
            emitter.emit(
                WorkActivityEvent,
                node="verification",
                item_id=activity_id_checking,
                activity_key="checking_evidence",
                status="started",
            )

        def finish_evidence_checking(*, failed: bool = False) -> None:
            nonlocal checking_finished
            if checking_started_at is None or checking_finished:
                return
            checking_finished = True
            emitter.emit(
                WorkActivityEvent,
                node="verification",
                item_id=activity_id_checking,
                activity_key="checking_evidence",
                status="failed" if failed else "completed",
                duration_ms=max(
                    0, int((time.perf_counter() - checking_started_at) * 1000)
                ),
            )

        usage_scope = ExitStack()
        usage_scope.enter_context(
            ai_usage_scope(
                user_id=request.metadata.get("user_id")
                or request.metadata.get("actor"),
                session_id=request.session_id,
                run_id=request.run_id,
                scenario="chat",
            )
        )
        try:
            provider = self._provider_registry.resolve(
                provider=request.provider,
                provider_model=request.provider_model,
            )
            turn_snapshot = TurnContextSnapshot.from_turn_request(request)
            if emit_started:
                emitter.emit(
                    RunStartedEvent,
                    node="turn",
                    input=request.query,
                    thread_id=request.session_id,
                    assistant_id=request.assistant_id,
                    metadata=thaw_json_object(request.metadata),
                )

            stage = "admission"
            activity_id = turn_snapshot.work_activity_item_id("matching_capabilities")
            emitter.emit(
                WorkActivityEvent,
                node="admission",
                item_id=activity_id,
                activity_key="matching_capabilities",
                status="started",
            )
            tool_pool_request = await self._services.tool_pool(request, provider)
            plan = plan_turn(request)
            admitted_metadata = thaw_json_object(request.metadata)
            admitted_metadata["turn_execution_kind"] = plan.execution_kind.value
            request = replace(request, metadata=admitted_metadata)
            turn_snapshot = TurnContextSnapshot.from_turn_request(request)
            emitter.emit(
                WorkActivityEvent,
                node="admission",
                item_id=activity_id,
                activity_key="matching_capabilities",
                status="completed",
                metadata={
                    "route": plan.route.value,
                    "execution_kind": plan.execution_kind.value,
                },
            )

            context = TurnExecutionContext(
                request=request,
                provider=provider,
                emitter=emitter,
                tool_pool_request=tool_pool_request,
                route=plan.route,
                execution_kind=plan.execution_kind,
                tool_runtime_state=turn_snapshot.tool_runtime_state,
                pending_input_source=pending_input_source,
                start_evidence_checking=start_evidence_checking,
            )

            stage = "agent"
            with sentry_sdk.start_span(op="runtime.model_loop", name="model_loop"):
                agent = await self._services.agent(context)
            context = replace(
                context,
                tool_runtime_state=agent.tool_runtime_state,
                rollout_response_items=agent.rollout_response_items,
                final_response_identity=agent.final_response_identity,
            )

            stage = "verification"
            start_evidence_checking()
            with sentry_sdk.start_span(op="runtime.verification", name="verification"):
                verification = await self._services.verification(context, agent)
            finish_evidence_checking()
            record = verification.record
            emitter.emit(
                VerificationEvent,
                node="verification",
                verifier=record.verifier,
                status=record.status,
                summary=record.summary,
                graph_hash=record.graph_hash,
                issues=record.issues,
                checked_claim_count=record.checked_claim_count,
                checked_mention_count=record.checked_mention_count,
                checked_formula_count=record.checked_formula_count,
                checked_citation_group_count=record.checked_citation_group_count,
            )

            stage = "finalize"
            artifacts = merge_artifact_payloads(agent.artifacts)
            usage_snapshot = run_usage_registry.get(request.run_id)
            output = RunOutput(
                document=verification.answer.document,
                attribution=verification.answer.attribution,
                publication=verification.publication,
                artifacts=artifacts,
                usage=agent.usage,
                duration_ms=max(0, int((time.perf_counter() - started_at) * 1000)),
                provider_model=(
                    usage_snapshot.provider_model
                    if usage_snapshot is not None
                    else provider.model
                ),
                provider_attempts=(
                    usage_snapshot.provider_attempts
                    if usage_snapshot is not None
                    else ProviderAttemptSummary()
                ),
            )
            memory = cited_memories(verification.answer.attribution)
            published_final_identity = agent.final_response_identity
            if memory:
                published_final_identity = published_final_identity.model_copy(
                    update={"memory_citation": memory}
                )
                if (
                    memory.rollout_ids
                    and turn_snapshot.user_id
                    and self._services.record_memory_usage
                ):
                    await self._services.record_memory_usage(
                        turn_snapshot.user_id, memory
                    )
            for artifact in artifacts:
                emitter.emit(
                    ArtifactEvent,
                    node="finalize",
                    artifact=artifact,
                )
            emitter.emit(
                AnswerDocumentEvent,
                node="finalize",
                document=verification.answer.document,
                attribution=verification.answer.attribution,
                final_response_identity=published_final_identity,
            )
            emitter.emit(
                RunCompletedEvent,
                node="finalize",
                output=output,
                attribution_frontier=agent.attribution_snapshot,
                rollout_response_items=tuple(
                    thaw_json_object(item) for item in agent.rollout_response_items
                ),
                final_response_identity=published_final_identity,
            )
            outcome = TurnOutcome(
                request=request,
                provider=provider,
                status=TurnStatus.COMPLETED,
                events=emitter.events,
                output=output,
                tool_runtime_state=agent.tool_runtime_state,
                final_response_identity=published_final_identity,
            )
            return outcome
        except asyncio.CancelledError:
            finish_evidence_checking(failed=True)
            return self._fail(
                request=request,
                provider=provider,
                emitter=emitter,
                code="TURN_CANCELLED",
                message="Vestry turn was cancelled.",
                stage=stage,
                exception_type="CancelledError",
                retryable=True,
            )
        except DurableIntentLeaseLost:
            # SessionActor owns recovery; this worker cannot publish a failure.
            raise
        except OnlineSessionRequired as exc:
            finish_evidence_checking(failed=True)
            logger.info(
                "vestry_loop_session_unavailable",
                run_id=request.run_id,
                session_id=request.session_id,
                stage=stage,
            )
            return self._fail(
                request=request,
                provider=provider,
                emitter=emitter,
                code="ONLINE_SESSION_REQUIRED",
                message=str(exc),
                stage=stage,
                exception_type=type(exc).__name__,
                retryable=False,
            )
        except Exception as exc:
            finish_evidence_checking(failed=True)
            logger.exception(
                "vestry_loop_failed",
                run_id=request.run_id,
                session_id=request.session_id,
                user_id=(
                    request.metadata.get("user_id") or request.metadata.get("actor")
                ),
                provider=provider.name.value if provider else str(request.provider),
                model=provider.model if provider else request.provider_model,
                stage=stage,
                error=str(exc),
            )
            return self._fail(
                request=request,
                provider=provider,
                emitter=emitter,
                code=f"{stage.upper()}_FAILED",
                message=str(exc).strip() or f"Vestry loop {stage} failed",
                stage=stage,
                exception_type=exc.__class__.__name__,
                retryable=False,
                provider_status_code=getattr(exc, "status_code", None)
                or getattr(getattr(exc, "response", None), "status_code", None),
            )
        finally:
            usage_scope.close()
            if not emitter.closed:
                await emitter.close()

    async def close(self) -> None:
        """Drain loop-owned shadow work before closing shared provider transports.

        Shadow evaluation uses the same provider registry as the live turn.  The
        loop therefore owns both resources and must close them in that order.
        Concurrent/repeated shutdown requests join this lifecycle boundary
        instead of racing provider teardown against an evaluator still in flight.
        """

        async with self._lifecycle_lock:
            if self._closed:
                return

            self._closing = True
            try:
                pending = tuple(self._shadow_tasks)
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                    self._shadow_tasks.difference_update(pending)
                await self._provider_registry.close()
            except BaseException:
                # A cancelled/failed shutdown may be retried by its owner.  New
                # shadow submissions remain disabled only while close is active.
                self._closing = False
                raise
            else:
                self._closed = True

    def _fail(
        self,
        *,
        request: TurnRequest,
        provider: ResolvedProvider | None,
        emitter: RunEventEmitter,
        code: str,
        message: str,
        stage: str,
        exception_type: str,
        retryable: bool,
        provider_status_code: int | None = None,
    ) -> TurnOutcome:
        error = RunError(
            code=code,
            message=message,
            retryable=retryable,
            details={
                "stage": stage,
                "exception_type": exception_type,
                **(
                    {"provider_status_code": provider_status_code}
                    if provider_status_code is not None
                    else {}
                ),
            },
        )
        usage_snapshot = run_usage_registry.get(request.run_id)
        if emitter.terminal_event is None:
            emitter.emit(
                RunFailedEvent,
                node=stage,
                error=error,
                usage=(usage_snapshot.usage if usage_snapshot is not None else None),
                provider_model=(
                    usage_snapshot.provider_model
                    if usage_snapshot is not None
                    else (provider.model if provider is not None else None)
                ),
                provider_attempts=(
                    usage_snapshot.provider_attempts
                    if usage_snapshot is not None
                    else ProviderAttemptSummary()
                ),
            )
        return TurnOutcome(
            request=request,
            provider=provider,
            status=TurnStatus.FAILED,
            events=emitter.events,
            error=error,
        )

    def has_shadow_evaluation(self, outcome: TurnOutcome) -> bool:
        """Return whether the completed outcome owns a shadow-evaluation job."""

        return self._shadow_evaluation_runner is not None and outcome.output is not None

    async def run_shadow_evaluation(self, outcome: TurnOutcome) -> None:
        """Run the shadow evaluator as an explicitly scheduled terminal job.

        ``TurnCoordinator`` calls this only after the public terminal is durable
        and the accounting manifest is sealed.  The answer is already canonical;
        evaluator failure is reported through the accounting barrier and cannot
        rewrite the terminal outcome.
        """

        runner = self._shadow_evaluation_runner
        if runner is None or outcome.output is None:
            return
        if self._closing or self._closed:
            raise RuntimeError("Vestry Loop is closing")

        task: asyncio.Task[Any] | None = None
        try:
            task = runner.submit(
                ShadowEvaluationInput(
                    graph=outcome.output.attribution,
                    tags={
                        "provider": (
                            outcome.provider.name.value
                            if outcome.provider is not None
                            else ""
                        ),
                        "model": outcome.output.provider_model or "",
                    },
                )
            )
            if not isinstance(task, asyncio.Task):
                raise TypeError("ShadowEvaluationRunner.submit() must return a Task")
            self._shadow_tasks.add(task)
            evaluation = await task
            logger.info(
                "attribution_shadow_evaluation_completed",
                run_id=outcome.request.run_id,
                semantic_check_status=evaluation.tags.get("semantic_check_status"),
                semantic_checks_completed=len(evaluation.semantic_checks),
                checker_version=evaluation.checker_version,
            )
            for failure in evaluation.failures:
                logger.warning(
                    "attribution_shadow_evaluation_degraded",
                    run_id=outcome.request.run_id,
                    stage=failure.stage,
                    claim_id=failure.claim_id,
                    check_id=failure.check_id,
                    error=failure.message,
                    exception_type=failure.exception_type,
                )
            if evaluation.failures:
                raise RuntimeError("shadow evaluation completed with checker failures")
        finally:
            if task is not None:
                self._shadow_tasks.discard(task)


__all__ = ["TurnRun", "TurnStreamUpdate", "VestryLoop"]
