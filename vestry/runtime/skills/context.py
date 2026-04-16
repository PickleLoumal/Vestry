"""Request-scoped context for Skill tool (actor + memory for preferences)."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator

from vestry.infrastructure.rag.memory import MemoryService


@dataclass(frozen=True, slots=True)
class SkillInvocationContext:
    actor: str
    memory_service: MemoryService | None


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
    memory_service: MemoryService | None,
) -> Iterator[None]:
    token = skill_invocation_cv.set(
        SkillInvocationContext(
            actor=actor.strip() or "anonymous",
            memory_service=memory_service,
        )
    )
    try:
        yield
    finally:
        skill_invocation_cv.reset(token)
