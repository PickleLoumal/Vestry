from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal

from vestry.attribution.anchors import proposal_anchor
from vestry.orchestrator.tool_contract import ExecutionMode, ToolDef
from vestry.runtime.json_types import (
    freeze_json_object,
    thaw_json_object,
)

if TYPE_CHECKING:
    from vestry.orchestrator.tool_policy import PermissionDecision

TOOL_OUTCOME_SCHEMA_VERSION = 2
TOOL_INVOCATION_PIPELINE_REVISION = "7"
_DURABLE_OUTCOME_KIND = "vestry_tool_outcome"


class ToolOutcomeKind(StrEnum):
    SUCCEEDED = "succeeded"
    BLOCKED = "blocked"
    DEFERRED = "deferred"
    INPUT_REJECTED = "input_rejected"
    PREPARATION_FAILED = "preparation_failed"
    HANDLER_FAILED = "handler_failed"
    OUTPUT_REJECTED = "output_rejected"
    DEPENDENCY_UNAVAILABLE = "dependency_unavailable"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    EXECUTION_UNCERTAIN = "execution_uncertain"


class ToolHandlerExecutionState(StrEnum):
    NOT_STARTED = "not_started"
    STARTED = "started"
    COMPLETED = "completed"
    UNCERTAIN = "uncertain"


class ToolSideEffectState(StrEnum):
    NONE = "none"
    POSSIBLE = "possible"
    UNCERTAIN = "uncertain"


class ToolResponseAction(StrEnum):
    CONTINUE = "continue"
    REPAIR_CALL = "repair_call"
    CONTINUE_WITHOUT_RESULT = "continue_without_result"
    RETRY_RUNTIME = "retry_runtime"
    RECONCILE = "reconcile"


_EXPECTED_EXECUTION_STATES = {
    ToolOutcomeKind.SUCCEEDED: frozenset({ToolHandlerExecutionState.COMPLETED}),
    ToolOutcomeKind.BLOCKED: frozenset({ToolHandlerExecutionState.NOT_STARTED}),
    ToolOutcomeKind.DEFERRED: frozenset({ToolHandlerExecutionState.NOT_STARTED}),
    ToolOutcomeKind.INPUT_REJECTED: frozenset({ToolHandlerExecutionState.NOT_STARTED}),
    ToolOutcomeKind.PREPARATION_FAILED: frozenset(
        {ToolHandlerExecutionState.NOT_STARTED}
    ),
    ToolOutcomeKind.HANDLER_FAILED: frozenset(
        {
            ToolHandlerExecutionState.STARTED,
            ToolHandlerExecutionState.COMPLETED,
        }
    ),
    ToolOutcomeKind.OUTPUT_REJECTED: frozenset({ToolHandlerExecutionState.COMPLETED}),
    ToolOutcomeKind.DEPENDENCY_UNAVAILABLE: frozenset(
        {ToolHandlerExecutionState.STARTED}
    ),
    ToolOutcomeKind.TIMED_OUT: frozenset({ToolHandlerExecutionState.STARTED}),
    ToolOutcomeKind.CANCELLED: frozenset({ToolHandlerExecutionState.STARTED}),
    ToolOutcomeKind.EXECUTION_UNCERTAIN: frozenset(
        {ToolHandlerExecutionState.UNCERTAIN}
    ),
}

_EXPECTED_RESPONSE_ACTIONS = {
    ToolOutcomeKind.SUCCEEDED: frozenset({ToolResponseAction.CONTINUE}),
    ToolOutcomeKind.BLOCKED: frozenset(
        {ToolResponseAction.CONTINUE_WITHOUT_RESULT, ToolResponseAction.RECONCILE}
    ),
    ToolOutcomeKind.DEFERRED: frozenset({ToolResponseAction.CONTINUE_WITHOUT_RESULT}),
    ToolOutcomeKind.INPUT_REJECTED: frozenset({ToolResponseAction.REPAIR_CALL}),
    ToolOutcomeKind.PREPARATION_FAILED: frozenset(
        {ToolResponseAction.CONTINUE_WITHOUT_RESULT}
    ),
    ToolOutcomeKind.HANDLER_FAILED: frozenset(
        {
            ToolResponseAction.CONTINUE_WITHOUT_RESULT,
            ToolResponseAction.REPAIR_CALL,
        }
    ),
    ToolOutcomeKind.OUTPUT_REJECTED: frozenset(
        {ToolResponseAction.CONTINUE_WITHOUT_RESULT}
    ),
    ToolOutcomeKind.DEPENDENCY_UNAVAILABLE: frozenset(
        {ToolResponseAction.RETRY_RUNTIME, ToolResponseAction.RECONCILE}
    ),
    ToolOutcomeKind.TIMED_OUT: frozenset(
        {ToolResponseAction.RETRY_RUNTIME, ToolResponseAction.RECONCILE}
    ),
    ToolOutcomeKind.CANCELLED: frozenset(
        {ToolResponseAction.CONTINUE_WITHOUT_RESULT, ToolResponseAction.RECONCILE}
    ),
    ToolOutcomeKind.EXECUTION_UNCERTAIN: frozenset({ToolResponseAction.RECONCILE}),
}

_EXPECTED_SIDE_EFFECT_STATES = {
    ToolHandlerExecutionState.NOT_STARTED: frozenset({ToolSideEffectState.NONE}),
    ToolHandlerExecutionState.STARTED: frozenset(
        {ToolSideEffectState.NONE, ToolSideEffectState.UNCERTAIN}
    ),
    ToolHandlerExecutionState.COMPLETED: frozenset(
        {ToolSideEffectState.NONE, ToolSideEffectState.POSSIBLE}
    ),
    ToolHandlerExecutionState.UNCERTAIN: frozenset({ToolSideEffectState.UNCERTAIN}),
}


class ToolRuntimeFatalError(RuntimeError):
    """An invocation-pipeline invariant failed and the run cannot continue."""


class ToolDependencyUnavailableError(RuntimeError):
    """A handler could not reach a required runtime dependency."""

    def __init__(self, message: str, *, error_code: str) -> None:
        super().__init__(message)
        self.error_code = error_code


class ToolPermissionPreparationError(RuntimeError):
    """Permission scope preparation failed before the tool handler was invoked."""

    def __init__(self, message: str, *, error_code: str) -> None:
        super().__init__(message)
        self.error_code = error_code


def _default_summary(tool_name: str, output: object) -> str:
    if isinstance(output, Mapping):
        summary = output.get("summary")
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
    return f"Completed {tool_name}"


def _error_payload(
    *,
    tool_name: str,
    error_code: str,
    summary: str,
    details: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        **thaw_json_object(details),
        "error": True,
        "kind": "tool_error",
        "error_code": error_code,
        "tool_name": tool_name,
        "summary": summary,
    }


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    """Canonical result of one tool invocation policy pipeline.

    The outcome records whether execution happened, whether it may have caused
    side effects, and how the model loop should proceed. Every invocation emits
    one outcome; successful canonical results are always published.
    """

    tool_name: str
    kind: ToolOutcomeKind
    execution_state: ToolHandlerExecutionState
    side_effect_state: ToolSideEffectState
    response_action: ToolResponseAction
    summary: str
    error_code: str | None = None
    # A JSON string owns the snapshot without recursively rebuilding Python
    # proxy objects. Public consumers receive an independent decoded value.
    _output_json: str | None = field(default=None, repr=False)
    details: Mapping[str, Any] = field(default_factory=dict, repr=False)
    internal_error_type: str | None = field(default=None, repr=False)
    # Only the live scheduler uses this; public and durable payloads omit it.
    diagnostic_exception: Exception | None = field(
        default=None, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        tool_name = self.tool_name.strip()
        summary = self.summary.strip()
        if not tool_name:
            raise ValueError("tool outcome requires a tool name")
        if not summary:
            raise ValueError("tool outcome requires a summary")
        object.__setattr__(self, "tool_name", tool_name)
        object.__setattr__(self, "summary", summary)
        if self.error_code is not None:
            code = self.error_code.strip()
            if not code:
                raise ValueError("tool outcome error_code cannot be blank")
            object.__setattr__(self, "error_code", code)
        if self.internal_error_type is not None:
            error_type = self.internal_error_type.strip()
            object.__setattr__(self, "internal_error_type", error_type or None)
        object.__setattr__(self, "details", freeze_json_object(self.details))
        if self.kind is ToolOutcomeKind.SUCCEEDED and self.error_code is not None:
            raise ValueError("successful tool outcome cannot have an error_code")
        if self.kind is not ToolOutcomeKind.SUCCEEDED and self.error_code is None:
            raise ValueError("unsuccessful tool outcome requires an error_code")
        if self.kind is ToolOutcomeKind.SUCCEEDED:
            if self._output_json is None:
                raise ValueError("successful tool outcome requires canonical output")
            if self.response_action is not ToolResponseAction.CONTINUE:
                raise ValueError("successful tool outcome must continue the loop")

        expected_execution = _EXPECTED_EXECUTION_STATES[self.kind]
        if self.execution_state not in expected_execution:
            raise ValueError(
                f"{self.kind.value} cannot have execution state "
                f"{self.execution_state.value}"
            )
        expected_side_effects = _EXPECTED_SIDE_EFFECT_STATES[self.execution_state]
        if self.side_effect_state not in expected_side_effects:
            raise ValueError(
                f"{self.execution_state.value} execution cannot have side-effect "
                f"state {self.side_effect_state.value}"
            )
        expected_actions = _EXPECTED_RESPONSE_ACTIONS[self.kind]
        if self.response_action not in expected_actions:
            raise ValueError(
                f"{self.kind.value} cannot have response action "
                f"{self.response_action.value}"
            )
        if self.kind is ToolOutcomeKind.TIMED_OUT:
            expected_timeout_action = (
                ToolResponseAction.RETRY_RUNTIME
                if self.side_effect_state is ToolSideEffectState.NONE
                else ToolResponseAction.RECONCILE
            )
            if self.response_action is not expected_timeout_action:
                raise ValueError("timeout response must match side-effect certainty")
        if self.kind is ToolOutcomeKind.CANCELLED:
            expected_cancel_action = (
                ToolResponseAction.CONTINUE_WITHOUT_RESULT
                if self.side_effect_state is ToolSideEffectState.NONE
                else ToolResponseAction.RECONCILE
            )
            if self.response_action is not expected_cancel_action:
                raise ValueError(
                    "cancellation response must match side-effect certainty"
                )
        if self.kind is ToolOutcomeKind.HANDLER_FAILED:
            completed = self.execution_state is ToolHandlerExecutionState.COMPLETED
            if completed != (self._output_json is not None):
                raise ValueError(
                    "completed handler-reported failures require canonical output"
                )
        elif (
            self.kind is not ToolOutcomeKind.SUCCEEDED and self._output_json is not None
        ):
            raise ValueError(f"{self.kind.value} cannot carry canonical output")

    @property
    def has_canonical_output(self) -> bool:
        return self._output_json is not None

    @property
    def succeeded(self) -> bool:
        return self.kind is ToolOutcomeKind.SUCCEEDED

    @property
    def event_status(self) -> Literal["success", "error"]:
        return "success" if self.succeeded else "error"

    @property
    def handler_executed(self) -> bool:
        return self.execution_state is not ToolHandlerExecutionState.NOT_STARTED

    @property
    def retry_barrier_scope(self) -> Literal["operation", "tool"] | None:
        """Describe the intent-owned retry barrier created by this result."""

        if self.side_effect_state is ToolSideEffectState.UNCERTAIN:
            return "operation"
        if (
            self.kind is ToolOutcomeKind.HANDLER_FAILED
            and self.details.get("retryable") is False
        ):
            return "tool"
        return None

    @classmethod
    def succeeded_result(
        cls,
        *,
        tool_name: str,
        output: object,
        execution_mode: ExecutionMode = ExecutionMode.READ,
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.SUCCEEDED,
            execution_state=ToolHandlerExecutionState.COMPLETED,
            side_effect_state=(
                ToolSideEffectState.NONE
                if execution_mode is ExecutionMode.READ
                else ToolSideEffectState.POSSIBLE
            ),
            response_action=ToolResponseAction.CONTINUE,
            summary=_default_summary(tool_name, output),
            _output_json=json.dumps(
                output, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ),
        )

    @classmethod
    def from_handler_output(
        cls,
        *,
        tool_name: str,
        output: object,
        execution_mode: ExecutionMode = ExecutionMode.READ,
    ) -> ToolOutcome:
        if isinstance(output, ToolOutcome):
            if output.tool_name != tool_name:
                raise ToolRuntimeFatalError(
                    "runtime handler returned an outcome for a different tool"
                )
            if (
                output.execution_state is ToolHandlerExecutionState.NOT_STARTED
                or execution_mode is ExecutionMode.READ
            ):
                expected_side_effect_state = ToolSideEffectState.NONE
            elif output.execution_state is ToolHandlerExecutionState.COMPLETED:
                expected_side_effect_state = ToolSideEffectState.POSSIBLE
            else:
                expected_side_effect_state = ToolSideEffectState.UNCERTAIN
            if output.side_effect_state is not expected_side_effect_state:
                raise ToolRuntimeFatalError(
                    "runtime handler returned an outcome with incompatible "
                    "execution semantics"
                )
            return output
        if isinstance(output, Mapping) and output.get("error") is True:
            summary = _default_summary(tool_name, output)
            code = output.get("error_code")
            return cls(
                tool_name=tool_name,
                kind=ToolOutcomeKind.HANDLER_FAILED,
                execution_state=ToolHandlerExecutionState.COMPLETED,
                side_effect_state=(
                    ToolSideEffectState.NONE
                    if execution_mode is ExecutionMode.READ
                    else ToolSideEffectState.POSSIBLE
                ),
                response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
                summary=summary,
                error_code=(
                    code.strip()
                    if isinstance(code, str) and code.strip()
                    else "tool_reported_failure"
                ),
                _output_json=json.dumps(
                    output, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                ),
                details={"retryable": False}
                if output.get("retryable") is False
                else {},
            )
        return cls.succeeded_result(
            tool_name=tool_name,
            output=output,
            execution_mode=execution_mode,
        )

    @classmethod
    def permission_denied(
        cls,
        *,
        tool_name: str,
        decision: PermissionDecision,
    ) -> ToolOutcome:
        if decision.decision != "deny":
            raise ValueError("permission_denied requires a deny decision")
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.BLOCKED,
            execution_state=ToolHandlerExecutionState.NOT_STARTED,
            side_effect_state=ToolSideEffectState.NONE,
            response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
            summary=decision.reason or f"{tool_name} was denied before execution.",
            error_code="tool_permission_denied",
            details={
                "decision": "deny",
                "status": "resolved",
                **({"matched_rule": decision.rule_id} if decision.rule_id else {}),
            },
        )

    @classmethod
    def nonretryable_retry_blocked(
        cls,
        *,
        tool_name: str,
        prior_error_code: str,
        scope: Literal["operation", "tool"] = "tool",
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.BLOCKED,
            execution_state=ToolHandlerExecutionState.NOT_STARTED,
            side_effect_state=ToolSideEffectState.NONE,
            response_action=(
                ToolResponseAction.RECONCILE
                if scope == "operation"
                else ToolResponseAction.CONTINUE_WITHOUT_RESULT
            ),
            summary=(
                f"{tool_name} was not run again because the same operation may "
                "already have completed. Reconcile authoritative state before "
                "requesting a new operation."
                if scope == "operation"
                else f"{tool_name} was not run again because its prior failure was "
                "declared non-retryable."
            ),
            error_code="tool_nonretryable_retry_blocked",
            details={
                "retryable": False,
                "prior_error_code": prior_error_code,
                "retry_scope": scope,
            },
        )

    @classmethod
    def deferred(
        cls,
        *,
        tool_name: str,
        reason: str,
        summary: str,
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.DEFERRED,
            execution_state=ToolHandlerExecutionState.NOT_STARTED,
            side_effect_state=ToolSideEffectState.NONE,
            response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
            summary=summary,
            error_code=reason,
            details={"status": "not_executed", "reason": reason},
        )

    @classmethod
    def input_rejected(
        cls,
        *,
        tool_name: str,
        summary: str,
        details: Mapping[str, Any],
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.INPUT_REJECTED,
            execution_state=ToolHandlerExecutionState.NOT_STARTED,
            side_effect_state=ToolSideEffectState.NONE,
            response_action=ToolResponseAction.REPAIR_CALL,
            summary=summary,
            error_code="tool_input_contract_invalid",
            details=details,
        )

    @classmethod
    def preparation_failed(
        cls,
        *,
        tool_name: str,
        error: ToolPermissionPreparationError,
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.PREPARATION_FAILED,
            execution_state=ToolHandlerExecutionState.NOT_STARTED,
            side_effect_state=ToolSideEffectState.NONE,
            response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
            summary=str(error),
            error_code=error.error_code,
            details={"error_stage": "permission_preparation", "retryable": False},
            internal_error_type=type(error).__name__,
            diagnostic_exception=error,
        )

    @classmethod
    def handler_failed(
        cls,
        *,
        tool_name: str,
        error_type: str,
        execution_mode: ExecutionMode = ExecutionMode.READ,
        error_code: str = "tool_execution_failed",
        summary: str | None = None,
        diagnostic_exception: Exception | None = None,
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.HANDLER_FAILED,
            execution_state=ToolHandlerExecutionState.STARTED,
            side_effect_state=(
                ToolSideEffectState.NONE
                if execution_mode is ExecutionMode.READ
                else ToolSideEffectState.UNCERTAIN
            ),
            response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
            summary=summary or f"{tool_name} failed during execution.",
            error_code=error_code,
            internal_error_type=error_type,
            diagnostic_exception=diagnostic_exception,
        )

    @classmethod
    def repairable_handler_failure(
        cls,
        *,
        tool_name: str,
        error_type: str,
        error_code: str,
        summary: str,
        details: Mapping[str, Any],
    ) -> ToolOutcome:
        """Return a started handler rejection known to have committed nothing."""

        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.HANDLER_FAILED,
            execution_state=ToolHandlerExecutionState.STARTED,
            side_effect_state=ToolSideEffectState.NONE,
            response_action=ToolResponseAction.REPAIR_CALL,
            summary=summary,
            error_code=error_code,
            details=details,
            internal_error_type=error_type,
        )

    @classmethod
    def output_rejected(
        cls,
        *,
        tool_name: str,
        stage: str,
        cause_type: str,
        execution_mode: ExecutionMode = ExecutionMode.READ,
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.OUTPUT_REJECTED,
            execution_state=ToolHandlerExecutionState.COMPLETED,
            side_effect_state=(
                ToolSideEffectState.NONE
                if execution_mode is ExecutionMode.READ
                else ToolSideEffectState.POSSIBLE
            ),
            response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
            summary=(
                f"{tool_name} produced an invalid result. Continue without this "
                "tool result."
            ),
            error_code="tool_output_contract_invalid",
            details={
                "error_type": "tool_output_contract_validation",
                "error_stage": stage,
                "retryable": False,
            },
            internal_error_type=cause_type,
        )

    @classmethod
    def dependency_unavailable(
        cls,
        *,
        tool_name: str,
        error_type: str,
        error_code: str,
        execution_mode: ExecutionMode = ExecutionMode.READ,
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.DEPENDENCY_UNAVAILABLE,
            execution_state=ToolHandlerExecutionState.STARTED,
            side_effect_state=(
                ToolSideEffectState.NONE
                if execution_mode is ExecutionMode.READ
                else ToolSideEffectState.UNCERTAIN
            ),
            response_action=(
                ToolResponseAction.RETRY_RUNTIME
                if execution_mode is ExecutionMode.READ
                else ToolResponseAction.RECONCILE
            ),
            summary=f"{tool_name} is temporarily unavailable.",
            error_code=error_code,
            details={"retryable": execution_mode is ExecutionMode.READ},
            internal_error_type=error_type,
        )

    @classmethod
    def timed_out(
        cls,
        *,
        tool_name: str,
        deadline_seconds: float | None,
        execution_mode: ExecutionMode = ExecutionMode.READ,
    ) -> ToolOutcome:
        retryable = execution_mode is ExecutionMode.READ
        details: dict[str, Any] = {"retryable": retryable}
        if deadline_seconds is not None:
            details["deadline_seconds"] = deadline_seconds
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.TIMED_OUT,
            execution_state=ToolHandlerExecutionState.STARTED,
            side_effect_state=(
                ToolSideEffectState.NONE
                if execution_mode is ExecutionMode.READ
                else ToolSideEffectState.UNCERTAIN
            ),
            response_action=(
                ToolResponseAction.RETRY_RUNTIME
                if retryable
                else ToolResponseAction.RECONCILE
            ),
            summary=f"{tool_name} exceeded its execution deadline.",
            error_code="tool_timeout",
            details=details,
        )

    @classmethod
    def cancelled(
        cls,
        *,
        tool_name: str,
        execution_mode: ExecutionMode = ExecutionMode.READ,
    ) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.CANCELLED,
            execution_state=ToolHandlerExecutionState.STARTED,
            side_effect_state=(
                ToolSideEffectState.NONE
                if execution_mode is ExecutionMode.READ
                else ToolSideEffectState.UNCERTAIN
            ),
            response_action=(
                ToolResponseAction.CONTINUE_WITHOUT_RESULT
                if execution_mode is ExecutionMode.READ
                else ToolResponseAction.RECONCILE
            ),
            summary=f"{tool_name} was cancelled when the turn was interrupted.",
            error_code="tool_cancelled",
        )

    @classmethod
    def execution_uncertain(cls, *, tool_name: str) -> ToolOutcome:
        return cls(
            tool_name=tool_name,
            kind=ToolOutcomeKind.EXECUTION_UNCERTAIN,
            execution_state=ToolHandlerExecutionState.UNCERTAIN,
            side_effect_state=ToolSideEffectState.UNCERTAIN,
            response_action=ToolResponseAction.RECONCILE,
            summary=(
                f"{tool_name} may have completed before the runtime restarted. "
                "Verify authoritative state before retrying."
            ),
            error_code="tool_side_effect_requires_reconciliation",
            details={"retryable": False},
        )

    def with_canonical_output(self, output: object) -> ToolOutcome:
        completed_handler_failure = (
            self.kind is ToolOutcomeKind.HANDLER_FAILED
            and self.execution_state is ToolHandlerExecutionState.COMPLETED
        )
        if not self.succeeded and not completed_handler_failure:
            raise ToolRuntimeFatalError(
                "only a successful or completed handler outcome may replace its "
                "canonical output"
            )
        return replace(
            self,
            _output_json=json.dumps(
                output, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ),
            summary=(
                _default_summary(self.tool_name, output)
                if self.succeeded
                else self.summary
            ),
        )

    def canonical_payload(self) -> object | None:
        if self._output_json is None:
            return None
        return json.loads(self._output_json)

    def public_payload(self) -> object:
        if (
            self.kind in {ToolOutcomeKind.SUCCEEDED, ToolOutcomeKind.HANDLER_FAILED}
            and self._output_json is not None
        ):
            return json.loads(self._output_json)
        if self.kind is ToolOutcomeKind.DEFERRED:
            return {
                **thaw_json_object(self.details),
                "kind": "tool_deferred",
                "tool_name": self.tool_name,
                "summary": self.summary,
            }
        return _error_payload(
            tool_name=self.tool_name,
            error_code=self.error_code or "tool_failed",
            summary=self.summary,
            details=self.details,
        )

    def serialized_public_payload(self) -> str:
        """Reuse the validated JSON for canonical output; errors own their envelope."""
        if (
            self.kind in {ToolOutcomeKind.SUCCEEDED, ToolOutcomeKind.HANDLER_FAILED}
            and self._output_json is not None
        ):
            return self._output_json
        return serialize_model_output(self.public_payload())

    def evidence(self) -> list[dict[str, Any]] | None:
        output = self.canonical_payload()
        if not isinstance(output, Mapping):
            return None
        evidence = output.get("evidence")
        if not isinstance(evidence, list):
            return None
        materialized = [item for item in evidence if isinstance(item, dict)]
        return materialized or None

    def audit_record(self) -> dict[str, Any]:
        return {
            "schema_version": TOOL_OUTCOME_SCHEMA_VERSION,
            "kind": self.kind.value,
            "execution_state": self.execution_state.value,
            "side_effect_state": self.side_effect_state.value,
            "response_action": self.response_action.value,
            "error_code": self.error_code,
        }

    def telemetry_preview(self, *, duration_ms: int) -> dict[str, Any]:
        return {
            **self.audit_record(),
            "tool_name": self.tool_name,
            "duration_ms": duration_ms,
            "internal_error_type": self.internal_error_type,
        }

    def to_durable_payload(self) -> dict[str, Any]:
        return {
            "kind": _DURABLE_OUTCOME_KIND,
            "schema_version": TOOL_OUTCOME_SCHEMA_VERSION,
            "tool_name": self.tool_name,
            "outcome_kind": self.kind.value,
            "execution_state": self.execution_state.value,
            "side_effect_state": self.side_effect_state.value,
            "response_action": self.response_action.value,
            "summary": self.summary,
            "error_code": self.error_code,
            "canonical_output": self.canonical_payload(),
            "details": thaw_json_object(self.details),
            "internal_error_type": self.internal_error_type,
        }

    @classmethod
    def from_durable_payload(cls, payload: object) -> ToolOutcome:
        if not isinstance(payload, Mapping):
            raise ToolRuntimeFatalError("durable tool outcome must be an object")
        if payload.get("kind") != _DURABLE_OUTCOME_KIND:
            raise ToolRuntimeFatalError(
                "durable tool result predates the typed outcome contract"
            )
        if payload.get("schema_version") != TOOL_OUTCOME_SCHEMA_VERSION:
            raise ToolRuntimeFatalError("durable tool outcome version is unsupported")
        required_strings = {
            key: payload.get(key)
            for key in (
                "tool_name",
                "outcome_kind",
                "execution_state",
                "side_effect_state",
                "response_action",
                "summary",
            )
        }
        if not all(isinstance(value, str) for value in required_strings.values()):
            raise ToolRuntimeFatalError("durable tool outcome fields are invalid")
        details = payload.get("details")
        if not isinstance(details, Mapping):
            raise ToolRuntimeFatalError(
                "durable tool outcome details must be an object"
            )
        error_code = payload.get("error_code")
        internal_error_type = payload.get("internal_error_type")
        if error_code is not None and not isinstance(error_code, str):
            raise ToolRuntimeFatalError("durable tool outcome error_code is invalid")
        if internal_error_type is not None and not isinstance(internal_error_type, str):
            raise ToolRuntimeFatalError(
                "durable tool outcome internal_error_type is invalid"
            )
        try:
            return cls(
                tool_name=required_strings["tool_name"],
                kind=ToolOutcomeKind(required_strings["outcome_kind"]),
                execution_state=ToolHandlerExecutionState(
                    required_strings["execution_state"]
                ),
                side_effect_state=ToolSideEffectState(
                    required_strings["side_effect_state"]
                ),
                response_action=ToolResponseAction(required_strings["response_action"]),
                summary=required_strings["summary"],
                error_code=error_code,
                _output_json=(
                    json.dumps(
                        payload["canonical_output"],
                        ensure_ascii=False,
                        separators=(",", ":"),
                        allow_nan=False,
                    )
                    if payload.get("canonical_output") is not None
                    else None
                ),
                details=details,
                internal_error_type=internal_error_type,
            )
        except (TypeError, ValueError) as exc:
            raise ToolRuntimeFatalError("durable tool outcome is invalid") from exc

    def server_owned_answer_token(self, *, tool_def: ToolDef | None) -> str | None:
        if not self.succeeded:
            return None
        return server_owned_answer_token(
            tool_def=tool_def,
            output=self.canonical_payload(),
        )


def serialize_model_output(output: object) -> str:
    return json.dumps(
        output,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )


def function_call_output(*, call_id: str, output: object) -> dict[str, Any]:
    return {
        "type": "function_call_output",
        "call_id": call_id,
        "output": serialize_model_output(output),
    }


def permission_payload(
    *,
    tool_name: str,
    decision: PermissionDecision,
) -> dict[str, Any]:
    status = "pending" if decision.decision == "ask" else "resolved"
    payload: dict[str, Any] = {
        "kind": "tool_permission",
        "tool_name": tool_name,
        "decision": decision.decision,
        "status": status,
    }
    if decision.reason:
        payload["reason"] = decision.reason
    if decision.rule_id:
        payload["matched_rule"] = decision.rule_id
    return payload


def server_owned_answer_token(
    *,
    tool_def: ToolDef | None,
    output: object,
) -> str | None:
    if tool_def is None or tool_def.display.interaction_kind != "proposal":
        return None
    group_id = server_owned_proposal_group_id(output)
    if group_id is None:
        return None
    return proposal_anchor(group_id)


def server_owned_proposal_group_id(output: object) -> str | None:
    if not isinstance(output, Mapping) or output.get("error") is True:
        return None
    answer_part = output.get("answer_part")
    proposal_group = output.get("proposal_group")
    answer_token = output.get("answer_token")
    if (
        not isinstance(answer_part, Mapping)
        or answer_part.get("type") != "proposal_ref"
        or not isinstance(proposal_group, Mapping)
        or not isinstance(answer_token, str)
    ):
        return None
    part_group_id = answer_part.get("group_id")
    proposal_group_id = proposal_group.get("group_id")
    if (
        not isinstance(part_group_id, str)
        or not part_group_id.strip()
        or proposal_group_id != part_group_id
    ):
        return None
    try:
        expected_token = proposal_anchor(part_group_id)
    except ValueError:
        return None
    if answer_token != expected_token:
        return None
    return part_group_id


__all__ = [
    "TOOL_INVOCATION_PIPELINE_REVISION",
    "TOOL_OUTCOME_SCHEMA_VERSION",
    "ToolDependencyUnavailableError",
    "ToolHandlerExecutionState",
    "ToolOutcome",
    "ToolOutcomeKind",
    "ToolPermissionPreparationError",
    "ToolResponseAction",
    "ToolRuntimeFatalError",
    "ToolSideEffectState",
    "function_call_output",
    "permission_payload",
    "serialize_model_output",
    "server_owned_answer_token",
    "server_owned_proposal_group_id",
]
