"""Request-scoped context for Skill tool usage and activation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vestry.runtime.skills.registry import SkillRegistry


@dataclass(frozen=True, slots=True)
class SkillInvocationContext:
    actor: str
    allowed_skill_ids: tuple[str, ...] | None = None
    registry: SkillRegistry | None = None


skill_invocation_cv: ContextVar[SkillInvocationContext | None] = ContextVar(
    "skill_invocation_cv",
    default=None,
)


def get_skill_invocation_context() -> SkillInvocationContext | None:
    return skill_invocation_cv.get()


@contextmanager
def skill_invocation_scope(
    *,
    actor: str,
    allowed_skill_ids: tuple[str, ...] | None = None,
    registry: SkillRegistry | None = None,
) -> Iterator[None]:
    normalized_actor = actor.strip() or "anonymous"
    parent = get_skill_invocation_context()
    if registry is None and parent is not None and parent.actor == normalized_actor:
        registry = parent.registry
    if registry is not None and registry.owner_id not in (None, normalized_actor):
        raise ValueError("Skill registry belongs to another actor")
    token = skill_invocation_cv.set(
        SkillInvocationContext(
            actor=normalized_actor,
            allowed_skill_ids=(
                tuple(dict.fromkeys(allowed_skill_ids))
                if allowed_skill_ids is not None
                else None
            ),
            registry=registry,
        )
    )
    try:
        yield
    finally:
        skill_invocation_cv.reset(token)
