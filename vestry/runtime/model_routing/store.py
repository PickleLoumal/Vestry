"""Persist and load actor model preferences (RAG table)."""

from __future__ import annotations

from typing import Any, Protocol

from vestry.runtime.model_routing.preferences import UserModelPreferences


class ModelPreferencesRepository(Protocol):
    """Persistence boundary owned by the process composition root."""

    async def get_user_model_preferences(self, actor: str) -> dict[str, Any] | None: ...

    async def upsert_user_model_preferences(
        self,
        actor: str,
        payload: dict[str, Any],
    ) -> None: ...

    async def replace_user_model_preference_slots(
        self, actor: str, scope: list[str], payload: dict[str, Any]
    ) -> None: ...


async def load_user_model_preferences(
    repository: ModelPreferencesRepository,
    *,
    actor: str,
) -> UserModelPreferences:
    actor_key = actor.strip()
    if not actor_key:
        raise ValueError("actor is required for model preferences")
    payload = await repository.get_user_model_preferences(actor_key)
    return UserModelPreferences.from_payload(payload)


async def save_user_model_preferences(
    repository: ModelPreferencesRepository,
    *,
    actor: str,
    prefs: UserModelPreferences,
) -> None:
    actor_key = actor.strip()
    if not actor_key:
        raise ValueError("actor is required for model preferences")
    await repository.upsert_user_model_preferences(actor_key, prefs.to_payload())


__all__ = [
    "ModelPreferencesRepository",
    "load_user_model_preferences",
    "save_user_model_preferences",
]
