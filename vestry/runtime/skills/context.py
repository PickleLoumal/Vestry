"""Request-scoped context for Skill tool (actor + memory for preferences)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from vestry.infrastructure.rag.memory import MemoryService


@dataclass(frozen=True, slots=True)
class SkillInvocationContext:
    actor: str
    memory_service: MemoryService | None
    current_route: str | None = None
    active_ledger_id: str | None = None
    actor_role: str | None = None

    def activation_context(self) -> dict[str, Any]:
        return {
            "current_route": self.current_route,
            "active_ledger_id": self.active_ledger_id,
            "actor_role": self.actor_role,
        }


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
    current_route: str | None = None,
    active_ledger_id: str | None = None,
    actor_role: str | None = None,
) -> Iterator[None]:
    token = skill_invocation_cv.set(
        SkillInvocationContext(
            actor=actor.strip() or "anonymous",
            memory_service=memory_service,
            current_route=current_route.strip()
            if isinstance(current_route, str) and current_route.strip()
            else None,
            active_ledger_id=active_ledger_id.strip()
            if isinstance(active_ledger_id, str) and active_ledger_id.strip()
            else None,
            actor_role=actor_role.strip()
            if isinstance(actor_role, str) and actor_role.strip()
            else None,
        )
    )
    try:
        yield
    finally:
        skill_invocation_cv.reset(token)
