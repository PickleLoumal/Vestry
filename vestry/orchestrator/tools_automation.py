"""Chat-native Automation lifecycle and per-attempt memory tools."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

from vestry.automation.models import Automation, AutomationRun
from vestry.automation.service import (
    AutomationConflictError,
    AutomationService,
)
from vestry.automation.triggers import (
    apply_schedule_timezone,
    compute_next_schedule_match,
    validate_trigger_expression,
)
from vestry.ledger.business_date import get_actor_timezone
from vestry.orchestrator.runtime_context import (
    get_runtime_automation_id,
    get_runtime_provider,
    get_runtime_provider_model,
    get_runtime_run_id,
    get_runtime_user_id,
)
from vestry.orchestrator.tool_contract import (
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision, ToolPermissionContext
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.runtime.skills.registry import get_skill_registry

AUTOMATION_QUERY_TOOL_NAME = "automation_query"
AUTOMATION_MANAGE_TOOL_NAME = "automation_manage"
AUTOMATION_MEMORY_APPEND_TOOL_NAME = "automation_memory_append"

_INTERNAL_TOOL_NAMES = frozenset(
    {
        AUTOMATION_QUERY_TOOL_NAME,
        AUTOMATION_MANAGE_TOOL_NAME,
        AUTOMATION_MEMORY_APPEND_TOOL_NAME,
        "Skill",
        "tool_search",
        "tool_result_fetch",
    }
)


def _require_user_id() -> str:
    user_id = get_runtime_user_id()
    if not user_id:
        raise RuntimeError("Automation tools require an authenticated Chat user")
    return user_id


def _require_profile_timezone() -> str:
    timezone_name = get_actor_timezone()
    if not timezone_name:
        raise RuntimeError("Automation tools require the user's profile timezone")
    return timezone_name


def _require_uuid(value: object, *, field: str) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid UUID") from exc


def _json_value(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if hasattr(value, "value") and isinstance(value.value, str):
        return value.value
    return value


def _automation_payload(automation: Automation) -> dict[str, Any]:
    return _json_value(asdict(automation))


def _run_payload(run: AutomationRun) -> dict[str, Any]:
    return _json_value(asdict(run))


def _normal_name(value: str) -> str:
    return " ".join(value.casefold().split())


def _duplicate_candidates(
    name: str, automations: Sequence[Automation]
) -> list[Automation]:
    target = _normal_name(name)
    candidates: list[Automation] = []
    for automation in automations:
        existing = _normal_name(automation.name)
        if (
            target == existing
            or target in existing
            or existing in target
            or SequenceMatcher(None, target, existing).ratio() >= 0.84
        ):
            candidates.append(automation)
    return candidates


def _chat_only_permission(context: ToolPermissionContext) -> PermissionDecision:
    if context.request_ctx.mode == "automation" or context.request_ctx.automation_id:
        return PermissionDecision.deny(
            reason="Automations cannot inspect or manage Automation definitions.",
            rule_id="automation-self-management-denied",
        )
    return PermissionDecision.passthrough()


def _manage_permission(context: ToolPermissionContext) -> PermissionDecision:
    denied = _chat_only_permission(context)
    if denied.decision == "deny":
        return denied
    return PermissionDecision.ask(
        reason="Review this Automation change before it is applied.",
        rule_id="automation-mutation-confirmation",
    )


def _prepare_manage_permission(arguments: dict[str, Any]) -> dict[str, Any]:
    prepared = dict(arguments)
    user_id = _require_user_id()
    prepared["authorization_scope"] = f"Current user only ({user_id})"
    if str(prepared.get("action") or "").strip() != "create":
        return prepared

    prepared["provider"] = get_runtime_provider()
    prepared["model"] = get_runtime_provider_model()
    triggers = apply_schedule_timezone(
        validate_trigger_expression(prepared.get("triggers")),
        timezone=_require_profile_timezone(),
    )
    prepared["triggers"] = triggers
    next_run_at = compute_next_schedule_match(
        triggers,
        after=datetime.now(timezone.utc),
    )
    prepared["first_run_at"] = next_run_at.isoformat() if next_run_at else None
    return prepared


def _memory_tool_enabled(request: ToolPoolRequest) -> bool:
    return request.mode == "automation" and request.automation_id is not None


def _memory_permission(context: ToolPermissionContext) -> PermissionDecision:
    if _memory_tool_enabled(context.request_ctx):
        return PermissionDecision.allow()
    return PermissionDecision.deny(
        reason="Automation memory is only available inside an active attempt.",
        rule_id="automation-memory-runtime-only",
    )


def make_automation_tool_defs(
    *,
    service: AutomationService,
    catalog_provider: Callable[[], tuple[ToolDef, ...]],
) -> tuple[ToolDef, ToolDef, ToolDef]:
    async def query_handler(arguments: dict[str, Any]) -> dict[str, Any]:
        user_id = _require_user_id()
        action = str(arguments.get("action") or "list").strip()
        if action in {"list", "search"}:
            automations = await service.list_automations(user_id=user_id)
            query = str(arguments.get("query") or "").strip().casefold()
            if action == "search" and query:
                automations = [
                    item
                    for item in automations
                    if query in item.name.casefold()
                    or query in item.instruction.casefold()
                ]
            return {
                "summary": f"Found {len(automations)} Automations.",
                "automations": [_automation_payload(item) for item in automations],
            }
        if action == "capabilities":
            request = ToolPoolRequest(route="/automations", mode="automation")
            items: list[dict[str, Any]] = []
            for tool_def in catalog_provider():
                if tool_def.name in _INTERNAL_TOOL_NAMES or tool_def.is_native:
                    continue
                predicate = tool_def.semantics.is_enabled
                enabled = predicate is None or bool(predicate(request))
                items.append(
                    {
                        "name": tool_def.name,
                        "display_name": tool_def.display.user_facing_name
                        or tool_def.name,
                        "description": tool_def.display.search_hint
                        or tool_def.render_description(request),
                        "group": tool_def.display.group,
                        "is_read_only": bool(tool_def.semantics.is_read_only(request)),
                        "requires_user_interaction": (
                            tool_def.semantics.requires_user_interaction
                        ),
                        "is_executable": tool_def.custom_handler is not None
                        and enabled,
                    }
                )
            items.sort(key=lambda item: (item["group"], item["display_name"]))
            return {"summary": f"Found {len(items)} capabilities.", "items": items}
        if action == "skills":
            manifests = get_skill_registry().manifests_in_listing_order()
            items = [
                {
                    "id": manifest.id,
                    "name": manifest.name,
                    "description": manifest.description,
                }
                for manifest in manifests
            ]
            return {"summary": f"Found {len(items)} skills.", "items": items}

        automation_id = _require_uuid(
            arguments.get("automation_id"), field="automation_id"
        )
        if action == "get":
            automation = await service.get_automation(
                user_id=user_id,
                automation_id=automation_id,
            )
            return {
                "summary": f"Loaded Automation {automation.name}.",
                "automation": _automation_payload(automation),
            }
        if action == "runs":
            runs = await service.list_runs(
                user_id=user_id,
                automation_id=automation_id,
            )
            return {
                "summary": f"Found {len(runs)} runs.",
                "runs": [_run_payload(run) for run in runs],
            }
        if action == "memory":
            content = await service.get_memory(
                user_id=user_id,
                automation_id=automation_id,
            )
            return {"summary": "Loaded Automation memory.", "content": content}
        raise ValueError(f"unsupported automation_query action: {action}")

    def validate_capabilities(names: object) -> list[str]:
        if not isinstance(names, list):
            return []
        available = {
            tool_def.name: tool_def
            for tool_def in catalog_provider()
            if tool_def.name not in _INTERNAL_TOOL_NAMES
            and not tool_def.is_native
            and tool_def.custom_handler is not None
        }
        normalized = list(
            dict.fromkeys(str(item).strip() for item in names if str(item).strip())
        )
        unknown = [name for name in normalized if name not in available]
        if unknown:
            raise ValueError(f"unknown Automation capabilities: {', '.join(unknown)}")
        return normalized

    def validate_skills(values: object) -> list[str]:
        if not isinstance(values, list):
            return []
        registry = get_skill_registry()
        normalized: list[str] = []
        for value in values:
            skill_id = str(value).strip()
            manifest = registry.get(skill_id)
            if manifest is None:
                raise ValueError(f"unknown Automation skill: {skill_id}")
            if manifest.id not in normalized:
                normalized.append(manifest.id)
        return normalized

    async def manage_handler(arguments: dict[str, Any]) -> dict[str, Any]:
        user_id = _require_user_id()
        action = str(arguments.get("action") or "").strip()
        if action == "create":
            name = str(arguments.get("name") or "").strip()
            instruction = str(arguments.get("instruction") or "").strip()
            if not name or not instruction:
                raise ValueError("name and instruction are required")
            existing = await service.list_automations(user_id=user_id)
            duplicates = _duplicate_candidates(name, existing)
            if duplicates and arguments.get("allow_duplicate") is not True:
                labels = ", ".join(
                    f"{item.name} ({item.id})" for item in duplicates[:5]
                )
                raise AutomationConflictError(
                    "A similar Automation already exists. Ask whether to update "
                    f"or create a duplicate: {labels}"
                )
            enabled = validate_capabilities(arguments.get("enabled_tool_names"))
            skills = validate_skills(arguments.get("skill_ids"))
            execution_config = {
                "provider": get_runtime_provider(),
                "model": get_runtime_provider_model(),
                "options": arguments.get("options")
                if isinstance(arguments.get("options"), dict)
                else {},
                "web_search": arguments.get("web_search") is True,
                "skill_ids": skills,
                "enabled_tool_names": enabled,
            }
            grants = [
                {
                    "tool_name": tool_name,
                    "actions": ["invoke"],
                    "scope": {"user_id": user_id},
                }
                for tool_name in enabled
            ]
            automation = await service.create_automation(
                user_id=user_id,
                name=name,
                instruction=instruction,
                triggers=apply_schedule_timezone(
                    validate_trigger_expression(arguments.get("triggers")),
                    timezone=_require_profile_timezone(),
                ),
                execution_config=execution_config,
                grants=grants,
            )
            return {
                "summary": f"Created Automation {automation.name}.",
                "automation": _automation_payload(automation),
            }

        if action == "mark_reviewed":
            run = await service.mark_run_reviewed(
                user_id=user_id,
                run_id=_require_uuid(arguments.get("run_id"), field="run_id"),
            )
            return {
                "summary": "Marked Automation run reviewed.",
                "run": _run_payload(run),
            }

        automation_id = _require_uuid(
            arguments.get("automation_id"), field="automation_id"
        )
        if action == "update":
            current = await service.get_automation(
                user_id=user_id,
                automation_id=automation_id,
            )
            changes: dict[str, Any] = {}
            for key in ("name", "instruction"):
                if arguments.get(key) is not None:
                    changes[key] = str(arguments[key])
            if arguments.get("triggers") is not None:
                changes["triggers"] = apply_schedule_timezone(
                    validate_trigger_expression(arguments.get("triggers")),
                    timezone=_require_profile_timezone(),
                )
            execution_fields = {
                "provider",
                "model",
                "options",
                "web_search",
                "skill_ids",
                "enabled_tool_names",
            }
            if any(key in arguments for key in execution_fields):
                config = dict(current.execution_config)
                if "provider" in arguments:
                    config["provider"] = arguments.get("provider")
                if "model" in arguments:
                    config["model"] = arguments.get("model")
                if "options" in arguments:
                    config["options"] = (
                        arguments.get("options")
                        if isinstance(arguments.get("options"), dict)
                        else {}
                    )
                if "web_search" in arguments:
                    config["web_search"] = arguments.get("web_search") is True
                if "skill_ids" in arguments:
                    config["skill_ids"] = validate_skills(arguments.get("skill_ids"))
                if "enabled_tool_names" in arguments:
                    enabled = validate_capabilities(arguments.get("enabled_tool_names"))
                    config["enabled_tool_names"] = enabled
                    changes["grants"] = [
                        {
                            "tool_name": tool_name,
                            "actions": ["invoke"],
                            "scope": {"user_id": user_id},
                        }
                        for tool_name in enabled
                    ]
                changes["execution_config"] = config
            automation = await service.update_automation(
                user_id=user_id,
                automation_id=automation_id,
                changes=changes,
            )
            return {
                "summary": f"Updated Automation {automation.name}.",
                "automation": _automation_payload(automation),
            }
        if action == "pause":
            automation = await service.pause_automation(
                user_id=user_id, automation_id=automation_id
            )
            return {
                "summary": "Paused Automation.",
                "automation": _automation_payload(automation),
            }
        if action == "resume":
            automation = await service.resume_automation(
                user_id=user_id, automation_id=automation_id
            )
            return {
                "summary": "Resumed Automation.",
                "automation": _automation_payload(automation),
            }
        if action == "run_now":
            run = await service.run_now(user_id=user_id, automation_id=automation_id)
            return {"summary": "Queued Automation run.", "run": _run_payload(run)}
        if action == "reset_memory":
            content = await service.reset_memory(
                user_id=user_id, automation_id=automation_id
            )
            return {"summary": "Reset Automation memory.", "content": content}
        if action == "delete":
            await service.delete_automation(
                user_id=user_id, automation_id=automation_id
            )
            return {"summary": "Deleted Automation and archived its memory."}
        raise ValueError(f"unsupported automation_manage action: {action}")

    async def memory_handler(arguments: dict[str, Any]) -> dict[str, Any]:
        runtime_automation_id = get_runtime_automation_id()
        chat_run_id = get_runtime_run_id()
        if not runtime_automation_id or not chat_run_id:
            raise RuntimeError(
                "Automation memory can only be updated by an active attempt"
            )
        bullets = arguments.get("bullets")
        if not isinstance(bullets, list):
            raise ValueError("bullets must be an array of strings")
        attempt = await service.stage_memory_update(
            chat_run_id=chat_run_id,
            bullets=[str(item) for item in bullets],
        )
        return {
            "summary": "Staged this attempt's Automation memory update.",
            "automation_id": runtime_automation_id,
            "attempt_id": str(attempt.id),
            "memory_status": attempt.memory_status.value,
        }

    common_properties: dict[str, Any] = {
        "action": {"type": "string"},
        "automation_id": {"type": "string", "description": "Automation UUID."},
        "run_id": {"type": "string", "description": "Automation run UUID."},
        "name": {"type": "string"},
        "instruction": {
            "type": "string",
            "description": (
                "The complete user-facing Markdown prompt. Describe outcomes, "
                "rules, and output format only. Never include tool names, API "
                "arguments, or tool-call order."
            ),
        },
        "triggers": {
            "type": "object",
            "description": "Validated versioned schedule/event trigger expression.",
            "additionalProperties": True,
        },
        "provider": {"type": "string"},
        "model": {"type": "string"},
        "options": {"type": "object", "additionalProperties": True},
        "web_search": {"type": "boolean"},
        "skill_ids": {"type": "array", "items": {"type": "string"}},
        "enabled_tool_names": {"type": "array", "items": {"type": "string"}},
        "allow_duplicate": {"type": "boolean"},
    }
    query = ToolDef(
        name=AUTOMATION_QUERY_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "list",
                        "search",
                        "get",
                        "runs",
                        "memory",
                        "capabilities",
                        "skills",
                    ],
                },
                "automation_id": {"type": "string"},
                "query": {"type": "string"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        handler=query_handler,
        description_builder=(
            "Inspect the current user's Automations, their runs and attempt Chats, "
            "memory.md, skills, or executable capability catalog. Query before "
            "creating, updating, or deleting an Automation."
        ),
        semantics=ToolSemanticsSpec(),
        permissions=ToolPermissionSpec(check_permissions=_chat_only_permission),
        display=ToolDisplaySpec(
            user_facing_name="Automation query",
            group="automation",
            capability_kind="read",
            collapse_kind="list",
        ),
    )
    manage = ToolDef(
        name=AUTOMATION_MANAGE_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": common_properties,
            "required": ["action"],
            "additionalProperties": False,
        },
        handler=manage_handler,
        description_builder=(
            "Create or manage an Automation after gathering every required detail. "
            "All actions show a read-only confirmation card before execution."
        ),
        semantics=ToolSemanticsSpec(
            is_read_only=lambda _request: False,
            requires_user_interaction=True,
        ),
        permissions=ToolPermissionSpec(
            check_permissions=_manage_permission,
            prepare_permission_matcher=_prepare_manage_permission,
        ),
        catalog=ToolCatalogSpec(
            namespace="automation",
            permission_class="write",
            resource_claims=(ResourceClaim("automation", "*", "write"),),
        ),
        display=ToolDisplaySpec(
            user_facing_name="Automation",
            group="automation",
            capability_kind="action",
            interaction_kind="permission",
            result_surface="interaction",
            result_kind="approval",
        ),
    )
    memory = ToolDef(
        name=AUTOMATION_MEMORY_APPEND_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {
                "bullets": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 50,
                    "description": (
                        "Concise facts about what this attempt did and learned."
                    ),
                }
            },
            "required": ["bullets"],
            "additionalProperties": False,
        },
        handler=memory_handler,
        description_builder=(
            "Required final step for every Automation attempt. Stage concise bullets "
            "for this Automation's own memory.md before giving the final answer."
        ),
        semantics=ToolSemanticsSpec(
            is_enabled=_memory_tool_enabled,
            is_read_only=lambda _request: False,
        ),
        catalog=ToolCatalogSpec(
            namespace="automation",
            permission_class="write",
            resource_claims=(ResourceClaim("automation_memory", "*", "write"),),
        ),
        permissions=ToolPermissionSpec(check_permissions=_memory_permission),
        display=ToolDisplaySpec(
            user_facing_name="Automation memory",
            group="automation",
            capability_kind="action",
            collapse_kind="default",
        ),
    )
    return query, manage, memory


__all__ = [
    "AUTOMATION_MANAGE_TOOL_NAME",
    "AUTOMATION_MEMORY_APPEND_TOOL_NAME",
    "AUTOMATION_QUERY_TOOL_NAME",
    "make_automation_tool_defs",
]
