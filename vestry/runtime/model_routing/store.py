"""Persist and load actor model preferences (RAG table)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from vestry.logging import get_logger
from vestry.runtime.model_routing.preferences import UserModelPreferences
from vestry.runtime.model_routing.resolver import (
    bind_preferences,
    preferences_scope,
    reset_preferences,
)

if TYPE_CHECKING:
    from vestry.infrastructure.rag.memory import MemoryService

logger = get_logger(__name__)

# Process-wide MemoryService access for surfaces without a request-scoped
# service (Celery workers, background workflows). The web app registers its
# singleton provider at wiring time; worker processes fall back to one
# lazily constructed service.
_memory_provider: Callable[[], MemoryService | None] | None = None
_fallback_memory: MemoryService | None = None


def set_model_preferences_memory_provider(
    provider: Callable[[], MemoryService | None],
) -> None:
    """Register the process's canonical MemoryService accessor."""
    global _memory_provider
    _memory_provider = provider


def _preferences_memory() -> MemoryService | None:
    if _memory_provider is not None:
        try:
            return _memory_provider()
        except Exception as exc:
            logger.warning("model_prefs_memory_provider_failed", error=str(exc))
            return None
    global _fallback_memory
    if _fallback_memory is None:
        try:
            from vestry.config import get_settings
            from vestry.infrastructure.rag.memory import MemoryService

            _fallback_memory = MemoryService(
                default_user_id=get_settings().default_user_id
            )
        except Exception as exc:
            logger.warning("model_prefs_memory_init_failed", error=str(exc))
            return None
    return _fallback_memory


async def load_actor_model_preferences(actor: str) -> UserModelPreferences:
    """Load actor prefs using the process's registered MemoryService.

    For call sites (workers, background jobs) that do not carry their own
    MemoryService dependency. Failures degrade to empty preferences so the
    resolver falls through to settings/catalog defaults.
    """
    return await load_user_model_preferences(_preferences_memory(), actor=actor)


async def load_user_model_preferences(
    memory: MemoryService | None,
    *,
    actor: str,
) -> UserModelPreferences:
    if memory is None or not actor.strip():
        return UserModelPreferences()
    try:
        payload = await memory.get_user_model_preferences(actor.strip())
    except Exception as exc:
        logger.warning("model_prefs_load_failed", actor=actor[:16], error=str(exc))
        return UserModelPreferences()
    return UserModelPreferences.from_payload(payload)


async def save_user_model_preferences(
    memory: MemoryService,
    *,
    actor: str,
    prefs: UserModelPreferences,
) -> None:
    await memory.upsert_user_model_preferences(actor.strip(), prefs.to_payload())


async def bind_actor_model_preferences(
    memory: MemoryService | None,
    *,
    actor: str,
):
    """Load prefs for ``actor`` and bind them on the current context.

    Returns the ContextVar token so callers can ``reset_preferences(token)``.
    """
    prefs = await load_user_model_preferences(memory, actor=actor)
    return bind_preferences(prefs)


__all__ = [
    "bind_actor_model_preferences",
    "load_actor_model_preferences",
    "load_user_model_preferences",
    "preferences_scope",
    "reset_preferences",
    "save_user_model_preferences",
    "set_model_preferences_memory_provider",
]
