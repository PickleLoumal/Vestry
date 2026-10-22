"""Public execution contracts; importing a leaf must not load the executor."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .engine import TurnRun, TurnStreamUpdate, VestryLoop
    from .event_stream import (
        RunEventEmitter,
        RunEventEmitterClosedError,
        RunEventEmitterInvariantError,
    )
    from .execution import AgentTurnExecutor, AnswerVerifier, build_loop_services
    from .models import (
        AgentOutcome,
        ToolCallRecord,
        ToolResultRecord,
        TurnExecutionContext,
        TurnOutcome,
        TurnRequest,
        TurnRoute,
        TurnStatus,
        VerificationOutcome,
        VerificationRecord,
        VestryLoopServices,
    )
    from .prefetch import TurnPlan, TurnPrefetch


_EXPORTS = {
    "TurnRun": (".engine", "TurnRun"),
    "TurnStreamUpdate": (".engine", "TurnStreamUpdate"),
    "VestryLoop": (".engine", "VestryLoop"),
    "RunEventEmitter": (".event_stream", "RunEventEmitter"),
    "RunEventEmitterClosedError": (".event_stream", "RunEventEmitterClosedError"),
    "RunEventEmitterInvariantError": (".event_stream", "RunEventEmitterInvariantError"),
    "AgentTurnExecutor": (".execution", "AgentTurnExecutor"),
    "AnswerVerifier": (".execution", "AnswerVerifier"),
    "build_loop_services": (".execution", "build_loop_services"),
    "AgentOutcome": (".models", "AgentOutcome"),
    "ToolCallRecord": (".models", "ToolCallRecord"),
    "ToolResultRecord": (".models", "ToolResultRecord"),
    "TurnExecutionContext": (".models", "TurnExecutionContext"),
    "TurnOutcome": (".models", "TurnOutcome"),
    "TurnRequest": (".models", "TurnRequest"),
    "TurnRoute": (".models", "TurnRoute"),
    "TurnStatus": (".models", "TurnStatus"),
    "VerificationOutcome": (".models", "VerificationOutcome"),
    "VerificationRecord": (".models", "VerificationRecord"),
    "VestryLoopServices": (".models", "VestryLoopServices"),
    "TurnPlan": (".prefetch", "TurnPlan"),
    "TurnPrefetch": (".prefetch", "TurnPrefetch"),
}


def __getattr__(name: str) -> Any:
    try:
        module, attribute = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    value = getattr(import_module(module, __name__), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


__all__ = [
    "AgentOutcome",
    "AgentTurnExecutor",
    "AnswerVerifier",
    "RunEventEmitter",
    "RunEventEmitterClosedError",
    "RunEventEmitterInvariantError",
    "ToolCallRecord",
    "ToolResultRecord",
    "TurnExecutionContext",
    "TurnOutcome",
    "TurnPlan",
    "TurnPrefetch",
    "TurnRequest",
    "TurnRoute",
    "TurnRun",
    "TurnStatus",
    "TurnStreamUpdate",
    "VerificationOutcome",
    "VerificationRecord",
    "VestryLoop",
    "VestryLoopServices",
    "build_loop_services",
]
