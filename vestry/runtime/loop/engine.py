"""Turn-owned Vestry execution loop.

The loop is intentionally framework-free.  One run owns one provider snapshot,
one event emitter, one retrieval snapshot, and one model/tool loop.  Services
may publish progress through the emitter, but they cannot stamp or reorder the
public event envelope.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, replace
from typing import Any, TypeVar

import sentry_sdk

from vestry.attribution.contracts import (
    AnswerBlock,
    AnswerDocument,
    AttributedAnswer,
    AttributionIssue,
    BlockquoteBlock,
    ListBlock,
    ProposalRefBlock,
)
from vestry.attribution.evaluation import (
    ShadowEvaluationInput,
    ShadowEvaluationRunner,
)
from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.sentry_telemetry import runtime_trace
from vestry.logging import get_logger
from vestry.orchestrator.tool_outcome import server_owned_proposal_group_id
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
from vestry.runtime.json_types import thaw_json_object, thaw_json_value
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import (
    AgentOutcome,
    PendingTurnInputSource,
    TurnExecutionContext,
    TurnOutcome,
    TurnRequest,
    TurnStatus,
    VerificationOutcome,
    VestryLoopServices,
)
from vestry.runtime.loop.prefetch import TurnPrefetch
from vestry.runtime.providers.base import ProviderRegistry
from vestry.runtime.providers.contracts import ResolvedProvider
from vestry.runtime.run_usage import run_usage_registry

logger = get_logger(__name__)
_ItemT = TypeVar("_ItemT")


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
        prefetch: TurnPrefetch | None = None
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
            prefetch = TurnPrefetch.start(
                request=request,
                provider_registry=self._provider_registry,
                allowed_skill_ids=turn_snapshot.allowed_skill_ids_for_turn(),
                unlimited=tool_pool_request.unlimited,
            )
            with sentry_sdk.start_span(op="runtime.admission", name="admission"):
                plan = await prefetch.collect()
            admitted_metadata = thaw_json_object(request.metadata)
            admitted_metadata["turn_execution_kind"] = plan.execution_kind.value
            request = replace(request, metadata=admitted_metadata)
            turn_snapshot = TurnContextSnapshot.from_turn_request(request)
            emitter.emit(
                WorkActivityEvent,
                node="admission",
                item_id=activity_id,
                activity_key="matching_capabilities",
                status="failed" if plan.classifier_error else "completed",
                duration_ms=plan.classifier_latency_ms,
                metadata={
                    "match_count": (
                        None
                        if plan.classifier_error
                        else len(plan.recommended_skill_ids)
                    ),
                    "route": plan.route.value,
                    "execution_kind": plan.execution_kind.value,
                    "classifier_used": plan.classifier_used,
                    "classifier_error": plan.classifier_error,
                },
            )

            context = TurnExecutionContext(
                request=request,
                provider=provider,
                emitter=emitter,
                tool_pool_request=tool_pool_request,
                route=plan.route,
                execution_kind=plan.execution_kind,
                recommended_skill_ids=plan.recommended_skill_ids,
                tool_runtime_state=turn_snapshot.tool_runtime_state,
                pending_input_source=pending_input_source,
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
            verification = self._reconcile_proposal_anchors(agent, verification)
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
            published_final_identity = agent.final_response_identity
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
            if prefetch is not None:
                await prefetch.close()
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

    @staticmethod
    def _unique_by(items: Sequence[_ItemT], *, key: Any) -> tuple[_ItemT, ...]:
        seen: set[str] = set()
        ordered: list[_ItemT] = []
        for item in items:
            item_key = key(item)
            if item_key in seen:
                continue
            seen.add(item_key)
            ordered.append(item)
        return tuple(ordered)

    @staticmethod
    def _reconcile_proposal_anchors(
        agent: AgentOutcome,
        verification: VerificationOutcome,
    ) -> VerificationOutcome:
        expected_group_ids: list[str] = []
        expected_group_id_set: set[str] = set()
        for tool_result in agent.tool_results:
            if tool_result.status != "success" or tool_result.output is None:
                continue
            raw_output = thaw_json_value(tool_result.output)
            group_id = server_owned_proposal_group_id(raw_output)
            if group_id is not None and group_id not in expected_group_id_set:
                expected_group_ids.append(group_id)
                expected_group_id_set.add(group_id)

        seen: set[str] = set()
        changed = False

        def reconcile(children: tuple[AnswerBlock, ...]) -> tuple[AnswerBlock, ...]:
            nonlocal changed
            reconciled: list[AnswerBlock] = []
            for block in children:
                if isinstance(block, ProposalRefBlock):
                    if (
                        block.group_id not in expected_group_id_set
                        or block.group_id in seen
                    ):
                        changed = True
                        continue
                    seen.add(block.group_id)
                elif isinstance(block, ListBlock):
                    items = []
                    for item in block.items:
                        item_blocks = reconcile(item.blocks)
                        items.append(
                            item
                            if item_blocks == item.blocks
                            else item.model_copy(update={"blocks": item_blocks})
                        )
                    next_items = tuple(items)
                    if next_items != block.items:
                        block = block.model_copy(update={"items": next_items})
                elif isinstance(block, BlockquoteBlock):
                    nested = reconcile(block.blocks)
                    if nested != block.blocks:
                        block = block.model_copy(update={"blocks": nested})
                reconciled.append(block)
            return tuple(reconciled)

        document = verification.answer.document
        blocks = list(reconcile(document.blocks))
        missing = [group_id for group_id in expected_group_ids if group_id not in seen]
        if missing:
            changed = True
            block_ids = {
                block.block_id
                for block in VestryLoop._walk_answer_blocks(tuple(blocks))
            }
            next_index = 1
            for group_id in missing:
                while True:
                    block_id = (
                        f"{document.document_id}:proposal-reconciled:{next_index:04d}"
                    )
                    next_index += 1
                    if block_id not in block_ids:
                        break
                block_ids.add(block_id)
                blocks.append(ProposalRefBlock(block_id=block_id, group_id=group_id))

        if not changed:
            return verification

        issue = AttributionIssue(
            code="PROPOSAL_ANCHOR_RECONCILED",
            severity="warning",
            message=(
                "Proposal answer anchors were reconciled with validated "
                "server-owned proposal results."
            ),
        )
        rebuilt_document = AnswerDocument.create(
            document_id=document.document_id,
            revision=document.revision,
            visibility=document.visibility,
            blocks=tuple(blocks),
            plain_text=document.plain_text,
            suggested_actions=document.suggested_actions,
        )
        graph = verification.answer.attribution.with_issues(
            (*verification.answer.attribution.issues, issue)
        )
        answer = AttributedAnswer(document=rebuilt_document, attribution=graph)
        record = replace(
            verification.record,
            status="flagged",
            summary="Answer delivered with verification flags.",
            graph_hash=graph.graph_hash,
            issues=(*verification.record.issues, issue),
        )
        return VerificationOutcome(answer=answer, record=record)

    @staticmethod
    def _walk_answer_blocks(
        blocks: tuple[AnswerBlock, ...],
    ) -> tuple[AnswerBlock, ...]:
        walked: list[AnswerBlock] = []
        for block in blocks:
            walked.append(block)
            if isinstance(block, ListBlock):
                for item in block.items:
                    walked.extend(VestryLoop._walk_answer_blocks(item.blocks))
            elif isinstance(block, BlockquoteBlock):
                walked.extend(VestryLoop._walk_answer_blocks(block.blocks))
        return tuple(walked)


__all__ = ["TurnRun", "TurnStreamUpdate", "VestryLoop"]
