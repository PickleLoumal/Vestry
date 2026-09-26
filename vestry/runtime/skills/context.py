"""Request-scoped context for Skill tool usage and activation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SkillInvocationContext:
    actor: str
    allowed_skill_ids: tuple[str, ...] | None = None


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
) -> Iterator[None]:
    token = skill_invocation_cv.set(
        SkillInvocationContext(
            actor=actor.strip() or "anonymous",
            allowed_skill_ids=(
                tuple(dict.fromkeys(allowed_skill_ids))
                if allowed_skill_ids is not None
                else None
            ),
        )
    )
    try:
        yield
    finally:
        skill_invocation_cv.reset(token)
