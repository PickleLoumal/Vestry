"""`Skill` tool handler — loads SKILL.md after discovery."""

from __future__ import annotations

import time
from typing import Any

from vestry.logging import get_logger
from vestry.orchestrator.tool_runtime_context import get_active_tool_runtime_state
from vestry.runtime.skills.context import get_skill_invocation_context
from vestry.runtime.skills.preferences import load_user_skill_preferences
from vestry.runtime.skills.registry import get_skill_registry

logger = get_logger(__name__)


async def skill_tool_handler(arguments: dict[str, Any]) -> dict[str, Any]:
    raw_name = arguments.get("skill")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return {
            "error": True,
            "summary": "Skill tool requires non-empty `skill` id.",
        }
    skill_id = raw_name.strip()
    args = arguments.get("args")
    args_str = str(args).strip() if args is not None else ""

    registry = get_skill_registry()
    manifest = registry.get(skill_id)
    if manifest is None:
        return {
            "error": True,
            "summary": f"Unknown skill `{skill_id}`.",
        }

    ctx = get_skill_invocation_context()
    actor = ctx.actor if ctx is not None else "anonymous"
    memory = ctx.memory_service if ctx is not None else None
    prefs = await load_user_skill_preferences(memory, actor=actor)
    if not prefs.is_enabled(skill_id, manifest):
        logger.info(
            "skill_denied",
            skill_id=skill_id,
            actor_prefix=actor[:12],
            reason="disabled_by_preference",
        )
        return {
            "error": True,
            "summary": f"Skill `{skill_id}` is disabled for this account.",
        }

    body = registry.load_body(skill_id)
    if body is None or not body.strip():
        return {
            "error": True,
            "summary": f"Skill `{skill_id}` has no readable content.",
        }

    record = {
        "skill_id": skill_id,
        "version": manifest.version,
        "invoked_at_ms": int(time.time() * 1000),
        "args": args_str,
        "allowed_tools": list(manifest.allowed_tools),
    }
    state = get_active_tool_runtime_state()
    if state is not None:
        state.record_invoked_skill(record)

    logger.info(
        "skill_invoked",
        skill_id=skill_id,
        actor_prefix=actor[:12],
        body_chars=len(body),
    )

    return {
        "summary": f"Loaded skill `{skill_id}`",
        "skill_id": skill_id,
        "display_name": manifest.display_name,
        "allowed_tools": list(manifest.allowed_tools),
        "protocol_markdown": body,
    }
