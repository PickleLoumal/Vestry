"""Actor-scoped application use-case context."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UseCaseContext:
    """Caller and subject identity for actor-scoped application services."""

    principal_actor: str
    subject_user_id: str
    is_admin: bool = False
    surface: str | None = None

    @classmethod
    def for_current_user(
        cls, actor: str, *, surface: str | None = None
    ) -> UseCaseContext:
        return cls(
            principal_actor=actor,
            subject_user_id=actor,
            is_admin=False,
            surface=surface,
        )
