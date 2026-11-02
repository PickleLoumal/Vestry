from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from vestry.orchestrator.tool_contract import ToolDef, ToolHandler
from vestry.orchestrator.tool_outcome import ToolPermissionPreparationError
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    tool_pool_request_from_payload,
    tool_pool_request_payload,
)
from vestry.runtime.json_types import freeze_json_value
from vestry.runtime.loop_state import ResponsesLoopState

PermissionDecisionType = Literal["allow", "ask", "deny", "passthrough"]


@dataclass(frozen=True, slots=True)
class PendingToolInvocation:
    """Serializable remainder of a provider tool batch across suspension."""

    index: int
    call_id: str
    wire_tool_name: str
    effective_tool_name: str
    tool_ref: str
    arguments: dict[str, Any]
    item_id: str | None = None
    output_index: int | None = None
    provider_turn: int = 0
    raw_arguments: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "arguments", dict(self.arguments))


@dataclass(frozen=True, slots=True)
class PendingToolPermission:
    session_id: str
    actor: str
    call_id: str
    wire_tool_name: str
    effective_tool_name: str
    tool_ref: str
    tool_snapshot_id: str
    tool_pool_request: Mapping[str, Any]
    arguments: dict[str, Any]
    previous_response_id: str
    provider: str
    provider_model: str | None
    original_query: str
    loop_state: ResponsesLoopState
    continuation_state: dict[str, Any] | None = None
    prepared_outputs: tuple[dict[str, Any], ...] = ()
    deferred_calls: tuple[PendingToolInvocation, ...] = ()
    attribution_snapshot: dict[str, Any] | None = None
    run_id: str | None = None
    runtime_metadata: dict[str, Any] | None = None
    item_id: str | None = None
    output_index: int | None = None
    provider_turn: int = 0
    raw_arguments: str | None = None

    def __post_init__(self) -> None:
        if not self.tool_snapshot_id.startswith("sha256:"):
            raise ValueError("Pending tool permission requires a tool snapshot id")
        canonical_request = freeze_json_value(
            tool_pool_request_payload(
                tool_pool_request_from_payload(self.tool_pool_request)
            )
        )
        if not isinstance(canonical_request, Mapping):
            raise TypeError("Pending tool permission request must be a JSON object")
        object.__setattr__(self, "tool_pool_request", canonical_request)
        object.__setattr__(self, "arguments", dict(self.arguments))
        object.__setattr__(
            self,
            "prepared_outputs",
            tuple(dict(output) for output in self.prepared_outputs),
        )
        if self.continuation_state is not None:
            object.__setattr__(
                self,
                "continuation_state",
                dict(self.continuation_state),
            )
        object.__setattr__(
            self,
            "deferred_calls",
            tuple(
                call
                if isinstance(call, PendingToolInvocation)
                else PendingToolInvocation(**call)
                for call in self.deferred_calls
            ),
        )
        if self.attribution_snapshot is not None:
            object.__setattr__(
                self,
                "attribution_snapshot",
                dict(self.attribution_snapshot),
            )
        if not isinstance(self.original_query, str) or not self.original_query.strip():
            raise ValueError(
                "Pending tool permission requires the exact original query"
            )
        if isinstance(self.run_id, str):
            object.__setattr__(self, "run_id", self.run_id.strip() or None)
        if self.runtime_metadata is not None:
            object.__setattr__(
                self,
                "runtime_metadata",
                dict(self.runtime_metadata),
            )
        if self.loop_state is None:
            raise ValueError(
                "Pending tool permission requires the canonical loop state"
            )
        object.__setattr__(
            self,
            "loop_state",
            ResponsesLoopState.from_payload(self.loop_state),
        )


@dataclass(frozen=True, slots=True)
class ToolPermissionResolution:
    approved: bool
    answers: dict[str, str] | None = None

    def __post_init__(self) -> None:
        if self.answers is None:
            return
        object.__setattr__(
            self,
            "answers",
            {str(key): str(value) for key, value in self.answers.items()},
        )


class InMemoryToolPermissionStore:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str, str], PendingToolPermission] = {}
        self._waiters: dict[
            tuple[str, str, str], asyncio.Future[ToolPermissionResolution]
        ] = {}
        # A UI can resolve immediately after the permission event is persisted,
        # before the Responses loop reaches ``wait_for_resolution``. Latch that
        # decision so scheduling cannot lose an approval in this narrow window.
        self._resolutions: dict[tuple[str, str, str], ToolPermissionResolution] = {}

    @staticmethod
    def _key(*, session_id: str, call_id: str, actor: str) -> tuple[str, str, str]:
        return (actor, session_id, call_id)

    def put(self, pending: PendingToolPermission) -> PendingToolPermission:
        self._items[
            self._key(
                session_id=pending.session_id,
                call_id=pending.call_id,
                actor=pending.actor,
            )
        ] = pending
        return pending

    def get(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
    ) -> PendingToolPermission:
        pending = self._items.get(
            self._key(session_id=session_id, call_id=call_id, actor=actor)
        )
        if pending is None:
            raise KeyError(f"Pending tool permission {call_id!r} was not found")
        if pending.actor != actor:
            raise KeyError(f"Pending tool permission {call_id!r} was not found")
        return pending

    def pop(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
    ) -> PendingToolPermission:
        pending = self.get(session_id=session_id, call_id=call_id, actor=actor)
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
        self._items.pop(key, None)
        self._resolutions.pop(key, None)
        waiter = self._waiters.pop(key, None)
        if waiter is not None and not waiter.done():
            waiter.cancel()
        return pending

    def pending_for_run(
        self, *, session_id: str, run_id: str
    ) -> tuple[PendingToolPermission, ...]:
        """Return only one canonical run's resident permission frontiers."""
        return tuple(
            pending
            for pending in self._items.values()
            if pending.session_id == session_id and pending.run_id == run_id
        )

    async def wait_for_resolution(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
    ) -> ToolPermissionResolution:
        self.get(session_id=session_id, call_id=call_id, actor=actor)
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
        latched = self._resolutions.pop(key, None)
        if latched is not None:
            return latched
        waiter = self._waiters.get(key)
        if waiter is None or waiter.done():
            waiter = asyncio.get_running_loop().create_future()
            self._waiters[key] = waiter
        try:
            return await waiter
        except asyncio.CancelledError:
            if self._waiters.get(key) is waiter:
                self._waiters.pop(key, None)
            raise

    def resolve(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        approved: bool,
        answers: dict[str, str] | None = None,
    ) -> bool:
        self.get(session_id=session_id, call_id=call_id, actor=actor)
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
        waiter = self._waiters.get(key)
        resolution = ToolPermissionResolution(approved=approved, answers=answers)
        if waiter is None or waiter.done():
            self._resolutions.setdefault(key, resolution)
            # The caller should attempt detached continuation. If the original
            # turn is still in the tiny yield-before-wait window, SessionActor
            # rejects that duplicate while the original consumes this latch.
            return False
        waiter.set_result(resolution)
        return True


@dataclass(frozen=True, slots=True)
class PermissionDecision:
    decision: PermissionDecisionType
    reason: str | None = None
    rule_id: str | None = None

    @classmethod
    def allow(cls) -> PermissionDecision:
        return cls(decision="allow")

    @classmethod
    def ask(
        cls,
        *,
        reason: str | None = None,
        rule_id: str | None = None,
    ) -> PermissionDecision:
        return cls(decision="ask", reason=reason, rule_id=rule_id)

    @classmethod
    def deny(
        cls,
        *,
        reason: str | None = None,
        rule_id: str | None = None,
    ) -> PermissionDecision:
        return cls(decision="deny", reason=reason, rule_id=rule_id)

    @classmethod
    def passthrough(
        cls,
        *,
        reason: str | None = None,
        rule_id: str | None = None,
    ) -> PermissionDecision:
        return cls(decision="passthrough", reason=reason, rule_id=rule_id)

    @property
    def blocks_execution(self) -> bool:
        return self.decision in {"ask", "deny"}


@dataclass(frozen=True, slots=True)
class ToolPermissionContext:
    call_id: str
    tool_name: str
    arguments: dict[str, object]
    tool_def: ToolDef
    request_ctx: ToolPoolRequest
    actor_id: str | None = None
    session_id: str | None = None


@dataclass(frozen=True, slots=True)
class ToolPermissionRule:
    rule_id: str
    decision: PermissionDecisionType
    reason: str | None = None
    tool_names: tuple[str, ...] = ()
    routes: tuple[str, ...] = ()
    modes: tuple[str, ...] = ()
    requires_user_interaction: bool | None = None
    permission_classes: tuple[Literal["read", "write", "dynamic"], ...] = ()
    open_world: bool | None = None

    def matches(self, context: ToolPermissionContext) -> bool:
        if self.tool_names and context.tool_name not in self.tool_names:
            return False
        if self.routes:
            route = context.request_ctx.route
            if route is None or route not in self.routes:
                return False
        if self.modes:
            mode = context.request_ctx.mode
            if mode is None or mode not in self.modes:
                return False

        semantics = context.tool_def.semantics
        if (
            self.requires_user_interaction is not None
            and semantics.requires_user_interaction
            is not self.requires_user_interaction
        ):
            return False

        if (
            self.permission_classes
            and context.tool_def.catalog.permission_class not in self.permission_classes
        ):
            return False

        if self.open_world is not None:
            is_open_world = bool(semantics.is_open_world(context.request_ctx))
            if is_open_world is not self.open_world:
                return False

        return True

    def to_decision(self) -> PermissionDecision:
        if self.decision == "allow":
            return PermissionDecision.allow()
        if self.decision == "ask":
            return PermissionDecision.ask(reason=self.reason, rule_id=self.rule_id)
        if self.decision == "deny":
            return PermissionDecision.deny(reason=self.reason, rule_id=self.rule_id)
        return PermissionDecision.passthrough(reason=self.reason, rule_id=self.rule_id)


class ToolPolicyEngine:
    def __init__(self, *, rules: tuple[ToolPermissionRule, ...] = ()) -> None:
        self._rules = rules

    def evaluate(self, context: ToolPermissionContext) -> PermissionDecision:
        checker = context.tool_def.permissions.check_permissions
        if checker is not None:
            checked = checker(context)
            normalized = _normalize_permission_decision(checked)
            if normalized is not None:
                return normalized

        for rule in self._rules:
            if rule.matches(context):
                return rule.to_decision()

        return PermissionDecision.allow()


async def prepare_tool_permission(
    engine: ToolPolicyEngine | AutomationToolPolicyEngine,
    context: ToolPermissionContext,
    handler: ToolHandler,
) -> tuple[PermissionDecision | None, ToolHandler]:
    """Prepare scope off-loop; report known failures through the tool scheduler."""
    try:
        return await asyncio.to_thread(engine.evaluate, context), handler
    except ToolPermissionPreparationError as exc:

        async def failed_preparation(
            _arguments: dict[str, Any],
            *,
            call_id: str,
            error: ToolPermissionPreparationError = exc,
        ) -> Any:
            del call_id
            raise error

        return None, failed_preparation


class AutomationToolPolicyEngine:
    """Evaluate one unattended turn against its confirmed grant snapshot."""

    def evaluate(self, context: ToolPermissionContext) -> PermissionDecision:
        checker = context.tool_def.permissions.check_permissions
        if checker is not None:
            checked = _normalize_permission_decision(checker(context))
            # ``passthrough`` means the tool-specific checker made no decision;
            # it must continue through Automation's allowlist/grant policy.
            # Only an explicit global ask/deny may short-circuit fail-closed
            # Automation evaluation.
            if checked is not None and checked.decision in {"ask", "deny"}:
                return checked
            if (
                checked is not None
                and checked.decision == "allow"
                and context.tool_name == "automation_finalize"
            ):
                return checked

        if context.tool_def.semantics.requires_user_interaction:
            return PermissionDecision.ask(
                reason=(
                    "This tool requires explicit user interaction before it can run."
                ),
                rule_id="requires-user-interaction",
            )

        enabled = context.request_ctx.enabled_tool_names
        explicitly_enabled = any(
            context.tool_def.matches_name(name) for name in enabled
        )
        is_automation = (
            context.request_ctx.mode == "automation"
            or context.request_ctx.automation_id is not None
        )
        if (is_automation and not explicitly_enabled) or (
            enabled and not explicitly_enabled
        ):
            return PermissionDecision.deny(
                reason="This tool is outside the Automation's enabled tool set.",
                rule_id="automation-tool-not-enabled",
            )

        if context.tool_def.catalog.permission_class != "write":
            return PermissionDecision.allow()

        for raw_grant in context.request_ctx.automation_grants:
            if self._grant_matches(raw_grant, context):
                return PermissionDecision(
                    decision="allow",
                    reason="Allowed by the confirmed Automation grant snapshot.",
                    rule_id="automation-grant",
                )

        return PermissionDecision.ask(
            reason="This mutating action is outside the confirmed Automation grants.",
            rule_id="automation-grant-required",
        )

    @staticmethod
    def _grant_matches(
        raw_grant: object,
        context: ToolPermissionContext,
    ) -> bool:
        if not isinstance(raw_grant, Mapping):
            return False
        if raw_grant.get("tool_name") != context.tool_name:
            return False
        actions = raw_grant.get("actions")
        if not isinstance(actions, (list, tuple, set)) or "invoke" not in actions:
            return False
        raw_scope = raw_grant.get("resource_scope", raw_grant.get("scope", {}))
        if not isinstance(raw_scope, Mapping):
            return False
        for key, expected in raw_scope.items():
            actual = (
                context.request_ctx.automation_user_id
                if key == "user_id"
                else context.arguments.get(key)
            )
            if actual is None:
                return False
            if isinstance(expected, (list, tuple, set)):
                if actual not in expected:
                    return False
            elif actual != expected:
                return False
        return True


def _normalize_permission_decision(value: object) -> PermissionDecision | None:
    if value is None:
        return None
    if isinstance(value, PermissionDecision):
        return value
    if isinstance(value, str):
        decision = value.strip().lower()
        if decision == "allow":
            return PermissionDecision.allow()
        if decision == "ask":
            return PermissionDecision.ask()
        if decision == "deny":
            return PermissionDecision.deny()
        if decision == "passthrough":
            return PermissionDecision.passthrough()
    return None


def build_default_tool_policy_engine(
    *,
    rules: tuple[ToolPermissionRule, ...] = (),
) -> ToolPolicyEngine:
    default_rules = (
        ToolPermissionRule(
            rule_id="requires-user-interaction",
            decision="ask",
            requires_user_interaction=True,
            reason="This tool requires explicit user interaction before it can run.",
        ),
        ToolPermissionRule(
            rule_id="mutating-tool",
            decision="ask",
            permission_classes=("write",),
            reason="This tool can modify state and requires approval before execution.",
        ),
    )
    return ToolPolicyEngine(rules=rules + default_rules)
