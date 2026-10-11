"""Explicit model-preference repository fixtures for runtime tests."""

from __future__ import annotations

from typing import Any

from vestry.runtime.model_routing import UserModelPreferences


class StaticModelPreferencesRepository:
    def __init__(self, preferences: UserModelPreferences | None = None) -> None:
        self._payload = (preferences or UserModelPreferences()).to_payload()

    async def get_user_model_preferences(self, actor: str) -> dict[str, Any]:
        if not actor.strip():
            raise ValueError("actor is required for model preferences")
        return dict(self._payload)

    async def upsert_user_model_preferences(
        self,
        actor: str,
        payload: dict[str, Any],
    ) -> None:
        if not actor.strip():
            raise ValueError("actor is required for model preferences")
        self._payload = dict(payload)

    async def replace_user_model_preference_slots(
        self, actor: str, scope: list[str], payload: dict[str, Any]
    ) -> None:
        if not actor.strip():
            raise ValueError("actor is required for model preferences")
        slots = {
            key: value
            for key, value in self._payload.get("slots", {}).items()
            if key not in scope
        }
        slots.update(payload.get("slots", {}))
        self._payload = {"version": 1, "slots": slots}


EMPTY_MODEL_PREFERENCES_REPOSITORY = StaticModelPreferencesRepository()


__all__ = [
    "EMPTY_MODEL_PREFERENCES_REPOSITORY",
    "StaticModelPreferencesRepository",
]
