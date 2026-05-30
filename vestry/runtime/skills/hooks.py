"""Backend skill hook engine.

This is the Python-side hook layer that the tool scheduler consults around
every tool call. Skills are advisory protocols: they can be marked active for
UI/telemetry and future hooks, but they must not restrict tool availability.
Custom user-authored hook scripts referenced by ``manifest.hooks`` are *not*
yet executed — that is deferred to a follow-up plan.

The engine pulls its "active skill" set from the request-scoped
``ToolRuntimeState`` so it survives across tool calls within a turn.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from vestry.logging import get_logger
from vestry.orchestrator.tool_runtime_context import get_active_tool_runtime_state
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import SkillRegistry, get_skill_registry

logger = get_logger(__name__)

@dataclass(frozen=True, slots=True)
class PreToolDecision:
    """Outcome of a pre-tool-call hook.

    ``allow=True`` lets the call proceed (with optionally rewritten
    ``modified_args``). ``allow=False`` blocks the call; the scheduler will
    return ``error_output`` to the model so the loop can adapt.
    """

    allow: bool
    reason: str | None = None
    modified_args: dict[str, Any] | None = None
    error_output: dict[str, Any] | None = None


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
    for sid in skill_ids:
        if sid in seen:
            continue
        seen.add(sid)
        manifest = registry.get(sid)
        if manifest is None:
            continue
        out.append(manifest)
    return out


class SkillHookEngine:
    """Stateless façade over the active-skill set in ``ToolRuntimeState``.

    All instances share the same data via the request-scoped state, so the
    engine itself can be constructed cheaply per tool call without leaking
    state between turns.
    """

    def __init__(self, registry: SkillRegistry | None = None) -> None:
        self._registry = registry or get_skill_registry()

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
        """Record ``manifest`` as active for the rest of the turn."""
        target = state if state is not None else get_active_tool_runtime_state()
        if target is None:
            logger.debug(
                "skill_on_load_no_state",
                skill_id=manifest.id,
            )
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
        """Inspect a tool call before it runs.

        ``allowed_tools`` in skill manifests is catalog metadata only. It must
        never block a runtime tool call: a loaded skill should guide behavior,
        not reduce the model's available tool surface.

        ``arguments`` is currently unused but kept on the signature so future
        hook implementations can rewrite or inspect arguments without a
        breaking signature change.
        """
        _ = (tool_name, arguments, state)
        return PreToolDecision(allow=True)

    def post_tool_call(
        self,
        tool_name: str,
        output: Any,
        *,
        state: ToolRuntimeState | None = None,
    ) -> Any:
        """Hook invoked after a tool returns. Currently a pass-through."""
        _ = (tool_name, state)
        return output


_default_engine: SkillHookEngine | None = None


def get_skill_hook_engine() -> SkillHookEngine:
    """Return a process-wide :class:`SkillHookEngine` (lazy-initialized)."""
    global _default_engine
    if _default_engine is None:
        _default_engine = SkillHookEngine()
    return _default_engine


__all__ = [
    "PreToolDecision",
    "SkillHookEngine",
    "get_skill_hook_engine",
]
