from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass

from pydantic import TypeAdapter

from vestry.attribution.evaluation import (
    ShadowEvaluationInput,
    ShadowEvaluationRunner,
)
from vestry.logging import get_logger
from vestry.orchestrator.langgraph.graph import GraphNodeServices, LangGraphApp
from vestry.orchestrator.langgraph.providers.base import ProviderRegistry
from vestry.orchestrator.langgraph.state import RuntimeGraphState
from vestry.orchestrator.langgraph.types import (
    GraphPhase,
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ResolvedProvider,
)
from vestry.runtime import (
    JsonValue,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RuntimeStreamEvent,
)
from vestry.runtime.contracts import RuntimeEventBase
from vestry.runtime.json_types import freeze_json_object
from vestry.runtime.run_usage import run_usage_registry

_RUNTIME_STREAM_EVENT_ADAPTER = TypeAdapter(RuntimeStreamEvent)
logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class GraphStreamUpdate:
    events: tuple[RuntimeStreamEvent, ...] = ()
    result: GraphRunResult | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "events", tuple(self.events))


class GraphRuntimeService:
    def __init__(
        self,
        *,
        node_services: GraphNodeServices | None = None,
        provider_registry: ProviderRegistry | None = None,
        app: LangGraphApp | None = None,
        shadow_evaluation_runner: ShadowEvaluationRunner | None = None,
    ) -> None:
        if app is None and node_services is None:
            raise ValueError("GraphRuntimeService requires a LangGraphApp or node services")

        self._shadow_evaluation_runner = shadow_evaluation_runner
        self._shadow_tasks: set[asyncio.Task] = set()
        if app is not None:
            self._app = app
            return

        assert node_services is not None
        self._app = LangGraphApp(
            node_services=node_services,
            provider_registry=provider_registry,
        )

    def compile(self):
        return self._app.compile()

    def build_initial_state(self, request: GraphRunRequest) -> RuntimeGraphState:
        return self._app.build_initial_state(request)

    async def invoke(self, request: GraphRunRequest) -> GraphRunResult:
        try:
            state = self.build_initial_state(request)
        except Exception as exc:
            return self._build_failed_result(
                request,
                code="PROVIDER_RESOLUTION_FAILED",
                message=str(exc).strip() or "Failed to resolve LangGraph provider",
                details={
                    "stage": "provider_resolution",
                    "exception_type": exc.__class__.__name__,
                },
            )

        try:
            compiled = self.compile()
        except Exception as exc:
            return self._build_failed_result(
                request,
                provider=state["provider"],
                current_phase=state["current_phase"],
                phase_history=tuple(state["phase_history"]),
                events=tuple(state["events"]),
                context=dict(state["context"]),
                code="GRAPH_COMPILE_FAILED",
                message=str(exc).strip() or "Failed to compile LangGraph runtime",
                details={
                    "stage": "graph_compile",
                    "exception_type": exc.__class__.__name__,
                },
            )

        try:
            final_state = await compiled.ainvoke(state)
        except Exception as exc:
            return self._build_failed_result(
                request,
                provider=state["provider"],
                current_phase=state["current_phase"],
                phase_history=tuple(state["phase_history"]),
                events=tuple(state["events"]),
                context=dict(state["context"]),
                code="GRAPH_INVOCATION_FAILED",
                message=str(exc).strip() or "LangGraph invocation failed",
                details={
                    "stage": "graph_invocation",
                    "exception_type": exc.__class__.__name__,
                },
            )

        try:
            result = self._app.to_result(final_state)
            self._submit_shadow_evaluation(result)
            return result
        except Exception as exc:
            (
                failure_provider,
                failure_phase,
                failure_history,
                failure_events,
                failure_context,
                failure_details,
            ) = self._extract_failure_state(final_state, fallback_state=state)
            return self._build_failed_result(
                request,
                provider=failure_provider,
                current_phase=failure_phase,
                phase_history=failure_history,
                events=failure_events,
                context=failure_context,
                code="GRAPH_RESULT_CONVERSION_FAILED",
                message=str(exc).strip() or "Failed to convert LangGraph state to result",
                details={
                    "stage": "result_conversion",
                    "exception_type": exc.__class__.__name__,
                    **failure_details,
                },
            )

    async def stream(self, request: GraphRunRequest) -> AsyncGenerator[GraphStreamUpdate, None]:
        try:
            state = self.build_initial_state(request)
        except Exception as exc:
            failure = self._build_failed_result(
                request,
                code="PROVIDER_RESOLUTION_FAILED",
                message=str(exc).strip() or "Failed to resolve LangGraph provider",
                details={
                    "stage": "provider_resolution",
                    "exception_type": exc.__class__.__name__,
                },
            )
            yield GraphStreamUpdate(events=failure.events, result=failure)
            return
        try:
            compiled = self.compile()
        except Exception as exc:
            failure = self._build_failed_result(
                request,
                provider=state["provider"],
                current_phase=state["current_phase"],
                phase_history=tuple(state["phase_history"]),
                events=tuple(state["events"]),
                context=dict(state["context"]),
                code="GRAPH_COMPILE_FAILED",
                message=str(exc).strip() or "Failed to compile LangGraph runtime",
                details={
                    "stage": "graph_compile",
                    "exception_type": exc.__class__.__name__,
                },
            )
            yield GraphStreamUpdate(events=failure.events, result=failure)
            return
        emitted_event_count = 0
        final_state: Mapping[str, object] | object = state

        try:
            async for mode, chunk in compiled.astream(
                state, stream_mode=["values", "custom"]
            ):
                if mode == "custom":
                    if isinstance(chunk, RuntimeEventBase):
                        yield GraphStreamUpdate(events=(chunk,))
                    continue

                final_state = chunk
                if not isinstance(chunk, Mapping):
                    continue

                snapshot_events = self._coerce_events(
                    chunk.get("events"),
                    fallback=(),
                )
                if len(snapshot_events) <= emitted_event_count:
                    continue

                new_events = snapshot_events[emitted_event_count:]
                emitted_event_count = len(snapshot_events)
                if new_events:
                    yield GraphStreamUpdate(events=new_events)
        except Exception as exc:
            failure = self._build_failed_result(
                request,
                provider=state["provider"],
                current_phase=state["current_phase"],
                phase_history=tuple(state["phase_history"]),
                events=(
                    tuple(final_state.get("events", ()))
                    if isinstance(final_state, Mapping)
                    else tuple(state["events"])
                ),
                context=(
                    dict(final_state.get("context", {}))
                    if isinstance(final_state, Mapping)
                    else dict(state["context"])
                ),
                code="GRAPH_INVOCATION_FAILED",
                message=str(exc).strip() or "LangGraph invocation failed",
                details={
                    "stage": "graph_invocation",
                    "exception_type": exc.__class__.__name__,
                },
            )
            yield GraphStreamUpdate(
                events=failure.events[emitted_event_count:],
                result=failure,
            )
            return

        try:
            result = self._app.to_result(final_state)  # type: ignore[arg-type]
        except Exception as exc:
            (
                failure_provider,
                failure_phase,
                failure_history,
                failure_events,
                failure_context,
                failure_details,
            ) = self._extract_failure_state(final_state, fallback_state=state)
            failure = self._build_failed_result(
                request,
                provider=failure_provider,
                current_phase=failure_phase,
                phase_history=failure_history,
                events=failure_events,
                context=failure_context,
                code="GRAPH_RESULT_CONVERSION_FAILED",
                message=str(exc).strip() or "Failed to convert LangGraph state to result",
                details={
                    "stage": "result_conversion",
                    "exception_type": exc.__class__.__name__,
                    **failure_details,
                },
            )
            yield GraphStreamUpdate(
                events=failure.events[emitted_event_count:],
                result=failure,
            )
            return

        self._submit_shadow_evaluation(result)
        yield GraphStreamUpdate(
            events=result.events[emitted_event_count:],
            result=result,
        )

    async def close(self) -> None:
        if self._shadow_tasks:
            await asyncio.gather(*tuple(self._shadow_tasks), return_exceptions=True)
        await self._app.close()

    def _submit_shadow_evaluation(self, result: GraphRunResult) -> None:
        runner = self._shadow_evaluation_runner
        if (
            runner is None
            or result.status is not GraphRunStatus.COMPLETED
            or result.output is None
        ):
            return
        task = runner.submit(
            ShadowEvaluationInput(
                graph=result.output.attribution,
                tags={
                    "provider": (
                        result.provider.name.value if result.provider is not None else ""
                    ),
                    "model": result.output.provider_model or "",
                },
            )
        )
        self._shadow_tasks.add(task)

        def _finished(completed: asyncio.Task) -> None:
            self._shadow_tasks.discard(completed)
            try:
                evaluation_result = completed.result()
            except Exception as exc:  # runner must never affect the answer path
                logger.warning(
                    "attribution_shadow_evaluation_failed",
                    run_id=result.request.run_id,
                    error=str(exc),
                )
                return
            for failure in evaluation_result.failures:
                logger.warning(
                    "attribution_shadow_evaluation_degraded",
                    run_id=result.request.run_id,
                    stage=failure.stage,
                    claim_id=failure.claim_id,
                    check_id=failure.check_id,
                    error=failure.message,
                    exception_type=failure.exception_type,
                )

        task.add_done_callback(_finished)

    @staticmethod
    def _extract_failure_state(
        final_state: object,
        *,
        fallback_state: Mapping[str, object],
    ) -> tuple[
        ResolvedProvider | None,
        GraphPhase | None,
        tuple[GraphPhase, ...],
        tuple[RuntimeStreamEvent, ...],
        Mapping[str, JsonValue],
        Mapping[str, JsonValue],
    ]:
        state_mapping = final_state if isinstance(final_state, Mapping) else None
        fallback_provider = fallback_state.get("provider")
        fallback_phase = fallback_state.get("current_phase")
        provider_value = (
            state_mapping.get("provider")
            if state_mapping is not None
            else fallback_provider
        )
        phase_value = (
            state_mapping.get("current_phase")
            if state_mapping is not None
            else fallback_phase
        )
        history_value = (
            state_mapping.get("phase_history")
            if state_mapping is not None
            else fallback_state.get("phase_history")
        )
        events_value = (
            state_mapping.get("events")
            if state_mapping is not None
            else fallback_state.get("events")
        )
        context_value = (
            state_mapping.get("context")
            if state_mapping is not None
            else fallback_state.get("context")
        )
        failure_events, event_details = GraphRuntimeService._coerce_events_with_details(
            events_value,
            fallback=fallback_state.get("events"),
        )
        failure_context, context_details = GraphRuntimeService._coerce_context_with_details(
            context_value,
            fallback=fallback_state.get("context"),
        )
        return (
            (
                provider_value
                if isinstance(provider_value, ResolvedProvider)
                else (
                    fallback_provider
                    if isinstance(fallback_provider, ResolvedProvider)
                    else None
                )
            ),
            (
                phase_value
                if isinstance(phase_value, GraphPhase)
                else fallback_phase if isinstance(fallback_phase, GraphPhase) else None
            ),
            GraphRuntimeService._coerce_phase_history(
                history_value,
                fallback=fallback_state.get("phase_history"),
            ),
            failure_events,
            failure_context,
            {**event_details, **context_details},
        )

    @staticmethod
    def _coerce_phase_history(
        value: object,
        *,
        fallback: object,
    ) -> tuple[GraphPhase, ...]:
        if isinstance(value, (list, tuple)) and all(
            isinstance(item, GraphPhase) for item in value
        ):
            return tuple(value)
        if isinstance(fallback, (list, tuple)) and all(
            isinstance(item, GraphPhase) for item in fallback
        ):
            return tuple(fallback)
        return ()

    @staticmethod
    def _coerce_events(
        value: object,
        *,
        fallback: object,
    ) -> tuple[RuntimeStreamEvent, ...]:
        events, _ = GraphRuntimeService._coerce_events_with_details(
            value,
            fallback=fallback,
        )
        return events

    @staticmethod
    def _coerce_context(
        value: object,
        *,
        fallback: object,
    ) -> Mapping[str, JsonValue]:
        context, _ = GraphRuntimeService._coerce_context_with_details(
            value,
            fallback=fallback,
        )
        return context

    @staticmethod
    def _event_sequence(event: object) -> int | None:
        sequence = getattr(event, "sequence", None)
        return sequence if isinstance(sequence, int) else None

    @staticmethod
    def _coerce_events_with_details(
        value: object,
        *,
        fallback: object,
    ) -> tuple[tuple[RuntimeStreamEvent, ...], Mapping[str, JsonValue]]:
        validated, details, used_primary = GraphRuntimeService._validated_event_prefix(value)
        if used_primary:
            return validated, details

        fallback_validated, _, used_fallback = GraphRuntimeService._validated_event_prefix(
            fallback
        )
        if used_fallback:
            return fallback_validated, {}
        return (), {}

    @staticmethod
    def _validated_event_prefix(
        value: object,
    ) -> tuple[tuple[RuntimeStreamEvent, ...], Mapping[str, JsonValue], bool]:
        if not isinstance(value, (list, tuple)):
            return (), {}, False

        validated_events: list[RuntimeStreamEvent] = []
        for index, event in enumerate(value):
            try:
                event_candidate = (
                    event.model_dump(mode="python")
                    if hasattr(event, "model_dump")
                    else event
                )
                validated_events.append(
                    _RUNTIME_STREAM_EVENT_ADAPTER.validate_python(
                        event_candidate,
                        from_attributes=False,
                    )
                )
            except Exception as exc:
                return (
                    tuple(validated_events),
                    {
                        "preserved_event_count": len(validated_events),
                        "dropped_event_count": len(value) - len(validated_events),
                        "first_invalid_event_index": index,
                        "first_invalid_event_type": event.__class__.__name__,
                        "first_invalid_event_error": exc.__class__.__name__,
                    },
                    True,
                )

        return tuple(validated_events), {}, True

    @staticmethod
    def _coerce_context_with_details(
        value: object,
        *,
        fallback: object,
    ) -> tuple[Mapping[str, JsonValue], Mapping[str, JsonValue]]:
        sanitized, details, used_primary = GraphRuntimeService._validated_context(value)
        if used_primary:
            return sanitized, details

        fallback_sanitized, _, used_fallback = GraphRuntimeService._validated_context(
            fallback
        )
        if used_fallback:
            return fallback_sanitized, {}
        return freeze_json_object({}), {}

    @staticmethod
    def _validated_context(
        value: object,
    ) -> tuple[Mapping[str, JsonValue], Mapping[str, JsonValue], bool]:
        if not isinstance(value, Mapping):
            return freeze_json_object({}), {}, False

        salvaged_context, dropped_paths = GraphRuntimeService._salvage_json_mapping(value)
        if not dropped_paths:
            return freeze_json_object(salvaged_context), {}, True

        return (
            freeze_json_object(salvaged_context),
            {
                "context_sanitized": True,
                "context_preserved_key_count": len(salvaged_context),
                "context_dropped_path_count": len(dropped_paths),
                "context_dropped_paths": dropped_paths,
            },
            True,
        )

    @staticmethod
    def _salvage_json_mapping(value: Mapping[object, object]) -> tuple[dict[str, object], list[str]]:
        salvaged: dict[str, object] = {}
        dropped_paths: list[str] = []

        for key, item in value.items():
            if not isinstance(key, str):
                dropped_paths.append(f"<key:{key!r}>")
                continue
            salvaged_item, item_dropped, keep_item = GraphRuntimeService._salvage_json_value(
                item,
                path=key,
            )
            dropped_paths.extend(item_dropped)
            if keep_item:
                salvaged[key] = salvaged_item

        return salvaged, dropped_paths

    @staticmethod
    def _salvage_json_value(
        value: object,
        *,
        path: str,
    ) -> tuple[object, list[str], bool]:
        if isinstance(value, (str, int, float, bool, type(None))):
            return value, [], True

        if isinstance(value, Mapping):
            salvaged_mapping: dict[str, object] = {}
            dropped_paths: list[str] = []
            for key, item in value.items():
                if not isinstance(key, str):
                    dropped_paths.append(f"{path}.<key:{key!r}>")
                    continue
                child_path = f"{path}.{key}"
                salvaged_item, item_dropped, keep_item = (
                    GraphRuntimeService._salvage_json_value(item, path=child_path)
                )
                dropped_paths.extend(item_dropped)
                if keep_item:
                    salvaged_mapping[key] = salvaged_item
            return salvaged_mapping, dropped_paths, True

        if isinstance(value, (list, tuple)):
            salvaged_items: list[object] = []
            dropped_paths: list[str] = []
            for index, item in enumerate(value):
                salvaged_item, item_dropped, keep_item = GraphRuntimeService._salvage_json_value(
                    item,
                    path=f"{path}[{index}]",
                )
                dropped_paths.extend(item_dropped)
                if keep_item:
                    salvaged_items.append(salvaged_item)
            return salvaged_items, dropped_paths, True

        return None, [path], False

    @staticmethod
    def _strip_terminal_events(
        events: tuple[RuntimeStreamEvent, ...],
    ) -> tuple[RuntimeStreamEvent, ...]:
        return tuple(
            event
            for event in events
            if not isinstance(event, (RunCompletedEvent, RunFailedEvent))
        )

    @staticmethod
    def _next_sequence(events: tuple[RuntimeStreamEvent, ...]) -> int:
        for event in reversed(events):
            sequence = GraphRuntimeService._event_sequence(event)
            if sequence is not None:
                return sequence + 1
        return 0

    @staticmethod
    def _build_failed_result(
        request: GraphRunRequest,
        *,
        code: str,
        message: str,
        details: Mapping[str, JsonValue],
        provider: ResolvedProvider | None = None,
        current_phase: GraphPhase | None = None,
        phase_history: tuple[GraphPhase, ...] = (),
        events: tuple = (),
        context: Mapping[str, JsonValue] | None = None,
    ) -> GraphRunResult:
        safe_phase_history = GraphRuntimeService._coerce_phase_history(
            phase_history,
            fallback=(),
        )
        validated_events = GraphRuntimeService._coerce_events(events, fallback=())
        safe_events = GraphRuntimeService._strip_terminal_events(validated_events)
        safe_context = GraphRuntimeService._coerce_context(context or {}, fallback={})
        safe_details = dict(details)
        stripped_terminal_event_count = len(validated_events) - len(safe_events)
        if stripped_terminal_event_count > 0:
            safe_details["stripped_terminal_event_count"] = stripped_terminal_event_count
        error = RunError(
            code=code,
            message=message,
            retryable=False,
            details=safe_details,
        )
        next_sequence = GraphRuntimeService._next_sequence(safe_events)
        usage_snapshot = run_usage_registry.get(request.run_id)
        failed_event = RunFailedEvent(
            run_id=request.run_id,
            sequence=next_sequence,
            node=current_phase.value if current_phase is not None else None,
            error=error,
            usage=usage_snapshot.usage if usage_snapshot is not None else None,
            provider_model=(
                usage_snapshot.provider_model
                if usage_snapshot is not None
                else (provider.model if provider is not None else None)
            ),
        )
        return GraphRunResult(
            request=request,
            provider=provider,
            status=GraphRunStatus.FAILED,
            current_phase=current_phase,
            phase_history=safe_phase_history,
            events=(*safe_events, failed_event),
            context=safe_context,
            output=None,
            error=error,
        )


__all__ = [
    "GraphRunRequest",
    "GraphRunResult",
    "GraphRuntimeService",
    "GraphStreamUpdate",
]
