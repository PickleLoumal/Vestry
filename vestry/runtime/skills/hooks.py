"""Controlled, typed skill-hook adapter for the tool invocation pipeline.

Skill manifests remain advisory metadata. Only process-owned Python hook
adapters supplied to :class:`SkillHookEngine` execute; manifest hook paths and
user-authored scripts are never imported or evaluated.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from vestry.logging import get_logger
from vestry.orchestrator.tool_outcome import ToolOutcome, ToolRuntimeFatalError
from vestry.orchestrator.tool_runtime_context import get_active_tool_runtime_state
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.json_types import freeze_json_object, thaw_json_object
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import SkillRegistry, get_skill_registry

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class PreToolHookContext:
    tool_name: str
    arguments: Mapping[str, Any]
    active_skill_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "arguments", freeze_json_object(self.arguments))


@dataclass(frozen=True, slots=True)
class PostToolHookContext:
    tool_name: str
    outcome: ToolOutcome
    active_skill_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PreToolDecision:
    action: Literal["proceed", "block"]
    arguments: Mapping[str, Any] = field(default_factory=dict)
    reason: str | None = None
    error_code: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "arguments", freeze_json_object(self.arguments))
        if self.action == "block" and not self.error_code:
            raise ValueError("blocking pre-tool hook decisions require an error_code")
        if self.action == "proceed" and self.error_code is not None:
            raise ValueError(
                "proceeding pre-tool hook decisions cannot have error_code"
            )

    @classmethod
    def proceed(cls, arguments: Mapping[str, Any]) -> PreToolDecision:
        return cls(action="proceed", arguments=arguments)

    @classmethod
    def block(
        cls,
        arguments: Mapping[str, Any],
        *,
        reason: str,
        error_code: str,
    ) -> PreToolDecision:
        return cls(
            action="block",
            arguments=arguments,
            reason=reason,
            error_code=error_code,
        )


@dataclass(frozen=True, slots=True)
class PostToolDecision:
    action: Literal["publish", "suppress"]
    reason: str | None = None
    error_code: str | None = None

    def __post_init__(self) -> None:
        if self.action == "suppress" and not self.error_code:
            raise ValueError("suppressed post-tool decisions require an error_code")
        if self.action == "publish" and self.error_code is not None:
            raise ValueError("published post-tool decisions cannot have error_code")

    @classmethod
    def publish(cls) -> PostToolDecision:
        return cls(action="publish")

    @classmethod
    def suppress(
        cls,
        *,
        reason: str,
        error_code: str,
    ) -> PostToolDecision:
        return cls(action="suppress", reason=reason, error_code=error_code)


class InternalSkillHook(Protocol):
    """Process-owned hook contract; manifests and user scripts cannot implement it."""

    def pre_tool_call(
        self,
        context: PreToolHookContext,
    ) -> PreToolDecision | None: ...

    def post_tool_call(
        self,
        context: PostToolHookContext,
    ) -> PostToolDecision | None: ...


def _state_active_skill_ids(state: ToolRuntimeState | None) -> tuple[str, ...]:
    if state is None:
        return ()
    return tuple(state.active_skills)


def _resolve_active_manifests(
    registry: SkillRegistry,
    skill_ids: Iterable[str],
) -> list[SkillManifest]:
    out: list[SkillManifest] = []
    seen: set[str] = set()
    for skill_id in skill_ids:
        if skill_id in seen:
            continue
        seen.add(skill_id)
        manifest = registry.get(skill_id)
        if manifest is not None:
            out.append(manifest)
    return out


class SkillHookEngine:
    """Apply deterministic process-owned hooks around every tool invocation."""

    def __init__(
        self,
        registry: SkillRegistry | None = None,
        *,
        internal_hooks: tuple[InternalSkillHook, ...] = (),
    ) -> None:
        self._registry = registry or get_skill_registry()
        self._internal_hooks = tuple(internal_hooks)

    @property
    def registry(self) -> SkillRegistry:
        return self._registry

    def active_manifests(
        self,
        state: ToolRuntimeState | None = None,
    ) -> tuple[SkillManifest, ...]:
        target = state if state is not None else get_active_tool_runtime_state()
        return tuple(
            _resolve_active_manifests(self._registry, _state_active_skill_ids(target))
        )

    def on_load(
        self,
        manifest: SkillManifest,
        *,
        state: ToolRuntimeState | None = None,
    ) -> None:
        target = state if state is not None else get_active_tool_runtime_state()
        if target is None:
            logger.debug("skill_on_load_no_state", skill_id=manifest.id)
            return
        before = list(target.active_skills)
        target.mark_skill_active(manifest.id)
        if target.active_skills != before:
            logger.info(
                "skill_active_set_updated",
                added=manifest.id,
                active=list(target.active_skills),
            )

    def pre_tool_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        state: ToolRuntimeState | None = None,
    ) -> PreToolDecision:
        target = state if state is not None else get_active_tool_runtime_state()
        active_skill_ids = _state_active_skill_ids(target)
        current_arguments = dict(arguments)
        for hook in self._internal_hooks:
            decision = hook.pre_tool_call(
                PreToolHookContext(
                    tool_name=tool_name,
                    arguments=current_arguments,
                    active_skill_ids=active_skill_ids,
                )
            )
            if decision is None:
                continue
            if not isinstance(decision, PreToolDecision):
                raise ToolRuntimeFatalError(
                    "internal skill pre-hook returned an invalid decision"
                )
            current_arguments = thaw_json_object(decision.arguments)
            if decision.action == "block":
                return decision
        return PreToolDecision.proceed(current_arguments)

    def post_tool_call(
        self,
        tool_name: str,
        outcome: ToolOutcome,
        *,
        state: ToolRuntimeState | None = None,
    ) -> PostToolDecision:
        target = state if state is not None else get_active_tool_runtime_state()
        context = PostToolHookContext(
            tool_name=tool_name,
            outcome=outcome,
            active_skill_ids=_state_active_skill_ids(target),
        )
        for hook in self._internal_hooks:
            decision = hook.post_tool_call(context)
            if decision is None:
                continue
            if not isinstance(decision, PostToolDecision):
                raise ToolRuntimeFatalError(
                    "internal skill post-hook returned an invalid decision"
                )
            if decision.action == "suppress":
                return decision
        return PostToolDecision.publish()


_default_engine: SkillHookEngine | None = None


def get_skill_hook_engine() -> SkillHookEngine:
    global _default_engine
    if _default_engine is None:
        _default_engine = SkillHookEngine()
    return _default_engine


__all__ = [
    "InternalSkillHook",
    "PostToolDecision",
    "PostToolHookContext",
    "PreToolDecision",
    "PreToolHookContext",
    "SkillHookEngine",
    "get_skill_hook_engine",
]
