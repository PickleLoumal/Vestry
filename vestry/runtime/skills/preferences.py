from __future__ import annotations

from typing import TYPE_CHECKING, Any

from vestry.logging import get_logger
from vestry.runtime.skills.models import UserSkillPreferences

if TYPE_CHECKING:
    from vestry.infrastructure.rag.memory import MemoryService

logger = get_logger(__name__)


async def load_user_skill_preferences(
    memory: MemoryService | None,
    *,
    actor: str,
) -> UserSkillPreferences:
    if memory is None or not actor.strip():
        return UserSkillPreferences()
    try:
        payload = await memory.get_user_skill_preferences(actor.strip())
    except Exception as exc:
        logger.warning("skill_prefs_load_failed", actor=actor[:16], error=str(exc))
        return UserSkillPreferences()
    return UserSkillPreferences.from_payload(payload)


async def save_user_skill_preferences(
    memory: MemoryService,
    *,
    actor: str,
    prefs: UserSkillPreferences,
) -> None:
    await memory.upsert_user_skill_preferences(actor.strip(), prefs.to_payload())
