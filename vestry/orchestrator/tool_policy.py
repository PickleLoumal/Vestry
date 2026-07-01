from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Literal

from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_pool import ToolPoolRequest

PermissionDecisionType = Literal["allow", "ask", "deny", "passthrough"]


@dataclass(frozen=True, slots=True)
class PendingToolPermission:
    session_id: str
    actor: str
    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    previous_response_id: str
    provider: str
    provider_model: str | None
    prepared_outputs: tuple[dict[str, Any], ...] = ()
    collected_facts: tuple[dict[str, Any], ...] = ()
    original_query: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "arguments", dict(self.arguments))
        object.__setattr__(
            self,
            "prepared_outputs",
            tuple(dict(output) for output in self.prepared_outputs),
        )
        object.__setattr__(
            self,
            "collected_facts",
            tuple(dict(fact) for fact in self.collected_facts),
        )
        if isinstance(self.original_query, str):
            object.__setattr__(
                self,
                "original_query",
                self.original_query.strip() or None,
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
        waiter = self._waiters.pop(key, None)
        if waiter is not None and not waiter.done():
            waiter.cancel()
        return pending

    async def wait_for_resolution(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
    ) -> ToolPermissionResolution:
        self.get(session_id=session_id, call_id=call_id, actor=actor)
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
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
        waiter = self._waiters.get(
            self._key(session_id=session_id, call_id=call_id, actor=actor)
        )
        if waiter is None or waiter.done():
            return False
        waiter.set_result(
            ToolPermissionResolution(approved=approved, answers=answers)
        )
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


@dataclass(frozen=True, slots=True)
class ToolPermissionRule:
    rule_id: str
    decision: PermissionDecisionType
    reason: str | None = None
    tool_names: tuple[str, ...] = ()
    routes: tuple[str, ...] = ()
    modes: tuple[str, ...] = ()
    requires_user_interaction: bool | None = None
    read_only: bool | None = None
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

        if self.read_only is not None:
            is_read_only = bool(semantics.is_read_only(context.request_ctx))
            if is_read_only is not self.read_only:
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
            read_only=False,
            reason="This tool can modify state and requires approval before execution.",
        ),
    )
    return ToolPolicyEngine(rules=rules + default_rules)
