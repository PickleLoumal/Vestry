"""`Skill` tool handler — loads SKILL.md after discovery."""

from __future__ import annotations

import time
from difflib import get_close_matches
from typing import Any

from vestry.logging import get_logger
from vestry.orchestrator.tool_runtime_context import get_active_tool_runtime_state
from vestry.runtime.skills.context import get_skill_invocation_context
from vestry.runtime.skills.registry import get_skill_registry
from vestry.runtime.skills.visibility import skill_is_visible, visible_skill_manifests

logger = get_logger(__name__)


def _skill_label_for_user(skill_id: str) -> str:
    """Plain skill name for user-visible UI copy (no code fences or backticks)."""
    return skill_id.replace("-", " ").strip()


async def skill_tool_handler(arguments: dict[str, Any]) -> dict[str, Any]:
    raw_name = arguments.get("skill")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return {
            "error": True,
            "summary": "Skill tool requires a non-empty skill id.",
        }
    requested_id = raw_name.strip()
    raw_resource = arguments.get("resource")
    if raw_resource is not None and (
        not isinstance(raw_resource, str) or not raw_resource.strip()
    ):
        return {
            "error": True,
            "summary": "Skill resource must be a non-empty relative Markdown path.",
        }
    requested_resource = raw_resource.strip() if isinstance(raw_resource, str) else None
    args = arguments.get("args")
    args_str = str(args).strip() if args is not None else ""

    registry = get_skill_registry()
    ctx = get_skill_invocation_context()
    manifest = registry.get(requested_id)
    if manifest is None:
        suggested_ids = get_close_matches(
            requested_id,
            [
                candidate.id
                for candidate in visible_skill_manifests(
                    registry,
                    allowed_skill_ids=ctx.allowed_skill_ids
                    if ctx is not None
                    else None,
                )
            ],
            n=3,
            cutoff=0.75,
        )
        return {
            "error": True,
            "error_code": "unknown_skill",
            "summary": f"Unknown skill {_skill_label_for_user(requested_id)}.",
            "suggested_skill_ids": suggested_ids,
            "note": (
                "No skill was loaded. Check the suggested skill IDs against the "
                "intended method, then retry Skill with the exact ID."
                if suggested_ids
                else "No skill was loaded. Choose an exact skill ID from the "
                "available skills discovery list before retrying."
            ),
        }
    skill_id = manifest.id
    if skill_id != requested_id:
        logger.info(
            "skill_alias_resolved",
            requested=requested_id,
            canonical=skill_id,
        )

    state = get_active_tool_runtime_state()
    actor = ctx.actor if ctx is not None else "anonymous"
    if not skill_is_visible(
        manifest, allowed_skill_ids=ctx.allowed_skill_ids if ctx is not None else None
    ):
        logger.info(
            "skill_denied",
            skill_id=skill_id,
            actor_prefix=actor[:12],
            reason="outside_turn_assignment",
        )
        return {
            "error": True,
            "summary": (
                f"Skill {_skill_label_for_user(skill_id)} is not available in "
                "this context."
            ),
        }

    # Idempotence guard: a skill already active this turn returns a short
    # acknowledgement instead of the full protocol body. Without this, a
    # model that re-plans after context compaction reloads the same skills,
    # re-inflates the context, and triggers the next compaction — an
    # unbounded loop. `args` containing "reload" bypasses the guard for the
    # legitimate case where the protocol text was compacted out of context.
    wants_reload = "reload" in args_str.lower()
    if (
        requested_resource is None
        and state is not None
        and skill_id in state.active_skills
        and not wants_reload
    ):
        logger.info(
            "skill_already_active",
            skill_id=skill_id,
            args=args_str,
        )
        skill_dir = registry.skill_dir(skill_id)
        return {
            "summary": f"{_skill_label_for_user(skill_id)} skill is already loaded",
            "skill_id": skill_id,
            "active_skill_id": skill_id,
            "display_name": manifest.display_name,
            "skill_root": str(skill_dir) if skill_dir is not None else None,
            "already_active": True,
            "note": (
                "This skill was already loaded in this turn; its protocol is "
                "binding and does not need to be loaded again. Do not re-load "
                "other already-active skills either. If the protocol text was "
                "removed from context by compaction and you need to re-read "
                'it, call Skill again with args="reload".'
            ),
        }

    skill_dir = registry.skill_dir(skill_id)
    if requested_resource is not None:
        if requested_resource == "SKILL.md":
            return {
                "error": True,
                "summary": (
                    "Load the skill entry point without resource; resource is for "
                    "companion Markdown files."
                ),
            }
        if state is None or skill_id not in state.active_skills:
            return {
                "error": True,
                "summary": (
                    f"Load {_skill_label_for_user(skill_id)} before reading one of "
                    "its companion resources."
                ),
            }
        body = registry.load_source_file_markdown(skill_id, requested_resource)
        if body is None or not body.strip():
            return {
                "error": True,
                "summary": (
                    f"Unknown or unreadable companion resource {requested_resource} "
                    f"for {_skill_label_for_user(skill_id)}."
                ),
            }
        if skill_dir is not None:
            body = (
                f"Base directory for this skill: {skill_dir}\n"
                f"Skill companion resource: {requested_resource}\n\n{body}"
            )
        logger.info(
            "skill_resource_loaded",
            skill_id=skill_id,
            resource=requested_resource,
            actor_prefix=actor[:12],
            body_chars=len(body),
        )
        return {
            "summary": (
                f"Reading {_skill_label_for_user(skill_id)} resource "
                f"{requested_resource}"
            ),
            "skill_id": skill_id,
            "active_skill_id": skill_id,
            "display_name": manifest.display_name,
            "skill_root": str(skill_dir) if skill_dir is not None else None,
            "resource": requested_resource,
            "protocol_markdown": body,
        }

    body = registry.load_body(skill_id)
    if body is None or not body.strip():
        return {
            "error": True,
            "summary": (
                f"Skill {_skill_label_for_user(skill_id)} has no readable content."
            ),
        }
    if skill_dir is not None:
        body = f"Base directory for this skill: {skill_dir}\n\n{body}"

    record = {
        "skill_id": skill_id,
        "version": manifest.version,
        "invoked_at_ms": int(time.time() * 1000),
        "args": args_str,
    }
    if state is not None:
        state.record_invoked_skill(record)
        state.mark_skill_active(manifest.id)

    logger.info(
        "skill_invoked",
        skill_id=skill_id,
        actor_prefix=actor[:12],
        body_chars=len(body),
    )

    summary = f"Learning {_skill_label_for_user(skill_id)} skill"

    return {
        "summary": summary,
        "skill_id": skill_id,
        "active_skill_id": skill_id,
        "display_name": manifest.display_name,
        "skill_root": str(skill_dir) if skill_dir is not None else None,
        "available_resources": tuple(
            name for name in registry.list_source_files(skill_id) if name != "SKILL.md"
        ),
        "resource_usage": (
            "Read a companion on demand by calling Skill again with the same skill "
            "id and its relative path in resource."
        ),
        "protocol_markdown": body,
    }
