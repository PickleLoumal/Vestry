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


EMPTY_MODEL_PREFERENCES_REPOSITORY = StaticModelPreferencesRepository()


__all__ = [
    "EMPTY_MODEL_PREFERENCES_REPOSITORY",
    "StaticModelPreferencesRepository",
]
