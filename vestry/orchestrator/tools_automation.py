"""Chat-native Automation lifecycle and per-attempt memory tools."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

from vestry.automation.models import Automation, AutomationRun
from vestry.automation.publication import (
    AUTOMATION_FINALIZATION_BODY_DESCRIPTION,
    AUTOMATION_FINALIZE_TOOL_DESCRIPTION,
    AUTOMATION_FINALIZE_TOOL_NAME,
    AUTOMATION_PUBLICATION_SUMMARY_DESCRIPTION,
    AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS,
    AUTOMATION_PUBLICATION_TITLE_DESCRIPTION,
    AUTOMATION_PUBLICATION_TITLE_MAX_CHARS,
    AutomationFinalizationDraft,
    AutomationFinalizationReceipt,
)
from vestry.automation.service import (
    AutomationConflictError,
    AutomationService,
)
from vestry.automation.triggers import (
    MAX_TRIGGER_WINDOW_SECONDS,
    apply_schedule_timezone,
    compute_next_schedule_match,
)
from vestry.ledger.business_date import get_actor_timezone
from vestry.orchestrator.automation_capabilities import (
    build_automation_capability_catalog,
    project_automation_capabilities,
)
from vestry.orchestrator.runtime_context import (
    get_runtime_automation_id,
    get_runtime_model_profile_id,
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
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision, ToolPermissionContext
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tool_runtime_context import get_active_tool_runtime_state
from vestry.runtime.skills.registry import get_skill_registry

AUTOMATION_QUERY_TOOL_NAME = "automation_query"
AUTOMATION_MANAGE_TOOL_NAME = "automation_manage"
_DEFAULT_QUERY_LIMIT = 20
_MAX_QUERY_LIMIT = 100
_DEFAULT_MEMORY_PAGE_CHARS = 12_000
_MAX_MEMORY_PAGE_CHARS = 50_000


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


def _automation_summary_payload(automation: Automation) -> dict[str, Any]:
    return _json_value(
        {
            "id": automation.id,
            "name": automation.name,
            "meta": automation.meta,
            "status": automation.status,
            "triggers": automation.triggers,
            "next_run_at": automation.next_run_at,
            "consecutive_failures": automation.consecutive_failures,
            "pause_reason": automation.pause_reason,
            "version": automation.version,
            "created_at": automation.created_at,
            "updated_at": automation.updated_at,
        }
    )


def _run_payload(run: AutomationRun) -> dict[str, Any]:
    return _json_value(asdict(run))


def _project_finalization_receipt_for_model(output: Any) -> dict[str, Any]:
    receipt = AutomationFinalizationReceipt.model_validate(output)
    return {
        "summary": receipt.summary,
        "publication": {
            "title": receipt.finalization.title,
            "summary": receipt.finalization.summary,
        },
        "memory_status": receipt.memory_status,
    }


def _bounded_int(
    value: object,
    *,
    default: int,
    maximum: int,
    field: str,
) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if parsed < 1 or parsed > maximum:
        raise ValueError(f"{field} must be between 1 and {maximum}")
    return parsed


def _pagination_scope(*parts: object) -> str:
    serialized = json.dumps(
        [_json_value(part) for part in parts],
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _encode_cursor(*, offset: int, scope: str) -> str:
    raw = json.dumps(
        {"version": 1, "offset": offset, "scope": scope},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(value: object, *, scope: str) -> int:
    cursor = str(value or "").strip()
    if not cursor:
        return 0
    try:
        padding = "=" * (-len(cursor) % 4)
        raw = base64.b64decode(
            cursor + padding,
            altchars=b"-_",
            validate=True,
        )
        payload = json.loads(raw.decode("utf-8"))
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or payload.get("scope") != scope
            or isinstance(payload.get("offset"), bool)
        ):
            raise ValueError
        offset = int(payload["offset"])
        if offset < 0:
            raise ValueError
        return offset
    except (
        binascii.Error,
        KeyError,
        TypeError,
        UnicodeDecodeError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError(
            "cursor must be an unchanged opaque cursor returned by this query"
        ) from exc


def _page(
    items: Sequence[Any],
    *,
    cursor: object,
    limit: int,
    scope: str,
) -> tuple[list[Any], str | None]:
    offset = _decode_cursor(cursor, scope=scope)
    if offset > len(items):
        raise ValueError("cursor is outside the current result set")
    page = list(items[offset : offset + limit])
    next_offset = offset + len(page)
    next_cursor = (
        _encode_cursor(offset=next_offset, scope=scope)
        if next_offset < len(items)
        else None
    )
    return page, next_cursor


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
        prepared.get("triggers"),
        timezone=_require_profile_timezone(),
    )
    prepared["triggers"] = triggers
    next_run_at = compute_next_schedule_match(
        triggers,
        after=datetime.now(timezone.utc),
    )
    prepared["first_run_at"] = next_run_at.isoformat() if next_run_at else None
    return prepared


def _finalize_tool_enabled(request: ToolPoolRequest) -> bool:
    return request.mode == "automation" and request.automation_id is not None


def _finalize_permission(context: ToolPermissionContext) -> PermissionDecision:
    if _finalize_tool_enabled(context.request_ctx):
        return PermissionDecision.allow()
    return PermissionDecision.deny(
        reason="Automation finalization is only available inside an active attempt.",
        rule_id="automation-finalize-runtime-only",
    )


def _automation_trigger_schema() -> dict[str, Any]:
    """Return the provider-visible contract for the public trigger AST."""

    definitions_ref = "#/properties/triggers/$defs"
    event_fields = [
        "account_id",
        "amount",
        "reporting_amount",
        "category",
        "currency",
        "description",
        "tags",
        "transaction_type",
    ]
    compare_operators = ["eq", "ne", "gt", "gte", "lt", "lte", "contains", "in"]
    scalar_value = {
        "anyOf": [
            {"type": "string"},
            {"type": "number"},
            {"type": "boolean"},
        ]
    }
    comparison_value = {
        "anyOf": [
            {"$ref": f"{definitions_ref}/scalarValue"},
            {
                "type": "array",
                "items": {"$ref": f"{definitions_ref}/scalarValue"},
            },
        ]
    }
    compare_condition = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["compare"]},
            "field": {"type": "string", "enum": event_fields},
            "operator": {"type": "string", "enum": compare_operators},
            "value": comparison_value,
        },
        "required": ["op", "field", "operator", "value"],
        "additionalProperties": False,
    }
    count_condition = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["aggregate"]},
            "function": {"type": "string", "enum": ["count"]},
            "window_seconds": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_TRIGGER_WINDOW_SECONDS,
                "description": "Positive lookback window in seconds.",
            },
            "operator": {"type": "string", "enum": compare_operators},
            "value": {"type": "number"},
        },
        "required": ["op", "function", "window_seconds", "operator", "value"],
        "additionalProperties": False,
    }
    sum_condition = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["aggregate"]},
            "function": {"type": "string", "enum": ["sum"]},
            "field": {
                "type": "string",
                "enum": ["amount", "reporting_amount"],
            },
            "window_seconds": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_TRIGGER_WINDOW_SECONDS,
                "description": "Positive lookback window in seconds.",
            },
            "operator": {"type": "string", "enum": compare_operators},
            "value": {"type": "number"},
        },
        "required": [
            "op",
            "function",
            "field",
            "window_seconds",
            "operator",
            "value",
        ],
        "additionalProperties": False,
    }
    condition_group = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["and", "or"]},
            "children": {
                "type": "array",
                "minItems": 2,
                "maxItems": 16,
                "items": {"$ref": f"{definitions_ref}/conditionNode"},
            },
        },
        "required": ["op", "children"],
        "additionalProperties": False,
    }
    profile_timezone = {
        "type": "string",
        "description": (
            "Optional persisted projection. Omit when authoring a trigger; Vestry "
            "always replaces it with the user's profile timezone before validation."
        ),
    }
    cron_schedule = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["cron"]},
            "expression": {
                "type": "string",
                "description": (
                    "Exactly five fields: minute hour day-of-month month day-of-week."
                ),
            },
            "timezone": profile_timezone,
        },
        "required": ["kind", "expression"],
        "additionalProperties": False,
    }
    interval_schedule = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["interval"]},
            "every": {
                "type": "integer",
                "minimum": 1,
                "maximum": 12,
                "description": "Number of selected interval units between runs.",
            },
            "unit": {"type": "string", "enum": ["day", "week", "month"]},
            "days_of_week": {
                "type": "array",
                "items": {"type": "integer", "minimum": 0, "maximum": 6},
                "minItems": 1,
                "maxItems": 7,
                "uniqueItems": True,
                "description": (
                    "Optional cron weekday numbers (Sunday=0) for week intervals."
                ),
            },
            "local_time": {
                "type": "string",
                "pattern": "^\\d{2}:\\d{2}$",
                "description": "Local wall-clock time in HH:MM format.",
            },
            "anchor_date": {
                "type": "string",
                "format": "date",
                "description": "ISO date that anchors the recurring interval.",
            },
            "timezone": profile_timezone,
        },
        "required": ["kind", "every", "unit", "local_time", "anchor_date"],
        "additionalProperties": False,
    }
    once_schedule = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["once"]},
            "run_at": {
                "type": "string",
                "format": "date-time",
                "description": "One future ISO-8601 date-time.",
            },
            "timezone": profile_timezone,
        },
        "required": ["kind", "run_at"],
        "additionalProperties": False,
    }
    schedule_trigger_node = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["schedule"]},
            "schedule": {
                "anyOf": [
                    {"$ref": f"{definitions_ref}/cronSchedule"},
                    {"$ref": f"{definitions_ref}/intervalSchedule"},
                    {"$ref": f"{definitions_ref}/onceSchedule"},
                ]
            },
        },
        "required": ["kind", "schedule"],
        "additionalProperties": False,
    }
    event_trigger_node = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["event"]},
            "event_type": {
                "type": "string",
                "enum": [
                    "ledger.transaction.created",
                    "ledger.transaction.updated",
                    "ledger.transaction.deleted",
                ],
            },
            "condition": {"$ref": f"{definitions_ref}/conditionNode"},
            "coalesce_seconds": {
                "type": "integer",
                "minimum": 0,
                "maximum": 86400,
            },
        },
        "required": ["kind", "event_type", "condition"],
        "additionalProperties": False,
    }
    and_trigger_group = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["and"]},
            "window_seconds": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_TRIGGER_WINDOW_SECONDS,
                "description": "Positive cross-trigger matching window in seconds.",
            },
            "children": {
                "type": "array",
                "minItems": 2,
                "maxItems": 16,
                "items": {"$ref": f"{definitions_ref}/triggerNode"},
            },
        },
        "required": ["op", "window_seconds", "children"],
        "additionalProperties": False,
    }
    or_trigger_group = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["or"]},
            "children": {
                "type": "array",
                "minItems": 2,
                "maxItems": 16,
                "items": {"$ref": f"{definitions_ref}/triggerNode"},
            },
        },
        "required": ["op", "children"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "description": (
            "Required for create and whenever update changes the trigger. Always "
            "pass the complete versioned expression. Canonical daily-interval example: "
            '{"version":1,"root":{"kind":"schedule","schedule":{"kind":"interval",'
            '"every":2,"unit":"day","local_time":"09:00",'
            '"anchor_date":"2026-07-31"}}}. Canonical cron example: '
            '{"version":1,"root":{"kind":"schedule","schedule":{"kind":"cron",'
            '"expression":"0 9 * * 1-5"}}}. Vestry injects the profile timezone.'
        ),
        "properties": {
            "version": {
                "type": "integer",
                "minimum": 1,
                "maximum": 1,
                "description": "Trigger expression version. Must be 1.",
            },
            "root": {"$ref": f"{definitions_ref}/triggerNode"},
        },
        "required": ["version", "root"],
        "additionalProperties": False,
        "$defs": {
            "scalarValue": scalar_value,
            "conditionNode": {
                "anyOf": [
                    compare_condition,
                    count_condition,
                    sum_condition,
                    condition_group,
                ]
            },
            "cronSchedule": cron_schedule,
            "intervalSchedule": interval_schedule,
            "onceSchedule": once_schedule,
            "triggerNode": {
                "anyOf": [
                    schedule_trigger_node,
                    event_trigger_node,
                    and_trigger_group,
                    or_trigger_group,
                ]
            },
        },
    }


def _automation_manage_action_variants() -> list[dict[str, Any]]:
    mutable_fields = [
        "name",
        "instruction",
        "meta",
        "triggers",
        "provider",
        "model",
        "options",
        "web_search",
        "skill_ids",
        "enabled_tool_names",
    ]
    return [
        {
            "properties": {"action": {"type": "string", "enum": ["create"]}},
            "required": [
                "action",
                "name",
                "instruction",
                "triggers",
                "enabled_tool_names",
            ],
        },
        {
            "properties": {"action": {"type": "string", "enum": ["update"]}},
            "required": ["action", "automation_id"],
            "anyOf": [{"required": [field]} for field in mutable_fields],
        },
        {
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "pause",
                        "resume",
                        "run_now",
                        "reset_memory",
                        "delete",
                    ],
                }
            },
            "required": ["action", "automation_id"],
        },
        {
            "properties": {"action": {"type": "string", "enum": ["mark_reviewed"]}},
            "required": ["action", "run_id"],
        },
    ]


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
            if query:
                automations = [
                    item
                    for item in automations
                    if query in item.name.casefold()
                    or query in item.instruction.casefold()
                ]
            limit = _bounded_int(
                arguments.get("limit"),
                default=_DEFAULT_QUERY_LIMIT,
                maximum=_MAX_QUERY_LIMIT,
                field="limit",
            )
            scope = _pagination_scope(
                "automations",
                query,
                [(item.id, item.version, item.updated_at) for item in automations],
            )
            page, next_cursor = _page(
                automations,
                cursor=arguments.get("cursor"),
                limit=limit,
                scope=scope,
            )
            return {
                "summary": (
                    f"Showing {len(page)} of {len(automations)} matching Automations."
                ),
                "automations": [_automation_summary_payload(item) for item in page],
                "total": len(automations),
                "has_more": next_cursor is not None,
                "next_cursor": next_cursor,
            }
        if action == "capabilities":
            request = ToolPoolRequest(route="/automations", mode="automation")
            items = [
                item.model_payload()
                for item in project_automation_capabilities(
                    catalog_provider(),
                    request=request,
                )
            ]
            query = str(arguments.get("query") or "").strip().casefold()
            if query:
                items = [
                    item
                    for item in items
                    if query
                    in json.dumps(
                        item,
                        ensure_ascii=False,
                        sort_keys=True,
                    ).casefold()
                ]
            limit = _bounded_int(
                arguments.get("limit"),
                default=_DEFAULT_QUERY_LIMIT,
                maximum=_MAX_QUERY_LIMIT,
                field="limit",
            )
            scope = _pagination_scope(
                "capabilities",
                query,
                [(item.get("name"), item.get("tool_ref")) for item in items],
            )
            page, next_cursor = _page(
                items,
                cursor=arguments.get("cursor"),
                limit=limit,
                scope=scope,
            )
            return {
                "summary": f"Showing {len(page)} of {len(items)} capabilities.",
                "items": page,
                "total": len(items),
                "has_more": next_cursor is not None,
                "next_cursor": next_cursor,
            }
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
            query = str(arguments.get("query") or "").strip().casefold()
            if query:
                items = [
                    item
                    for item in items
                    if query in item["name"].casefold()
                    or query in item["description"].casefold()
                ]
            limit = _bounded_int(
                arguments.get("limit"),
                default=_DEFAULT_QUERY_LIMIT,
                maximum=_MAX_QUERY_LIMIT,
                field="limit",
            )
            scope = _pagination_scope(
                "skills",
                query,
                [item["id"] for item in items],
            )
            page, next_cursor = _page(
                items,
                cursor=arguments.get("cursor"),
                limit=limit,
                scope=scope,
            )
            return {
                "summary": f"Showing {len(page)} of {len(items)} skills.",
                "items": page,
                "total": len(items),
                "has_more": next_cursor is not None,
                "next_cursor": next_cursor,
            }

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
            limit = _bounded_int(
                arguments.get("limit"),
                default=_DEFAULT_QUERY_LIMIT,
                maximum=_MAX_QUERY_LIMIT,
                field="limit",
            )
            scope = _pagination_scope(
                "runs",
                automation_id,
                [(run.id, run.updated_at) for run in runs],
            )
            page, next_cursor = _page(
                runs,
                cursor=arguments.get("cursor"),
                limit=limit,
                scope=scope,
            )
            return {
                "summary": f"Showing {len(page)} of {len(runs)} runs.",
                "runs": [_run_payload(run) for run in page],
                "total": len(runs),
                "has_more": next_cursor is not None,
                "next_cursor": next_cursor,
            }
        if action == "memory":
            content = await service.get_memory(
                user_id=user_id,
                automation_id=automation_id,
            )
            max_chars = _bounded_int(
                arguments.get("max_chars"),
                default=_DEFAULT_MEMORY_PAGE_CHARS,
                maximum=_MAX_MEMORY_PAGE_CHARS,
                field="max_chars",
            )
            scope = _pagination_scope("memory", automation_id, content)
            consumed = _decode_cursor(arguments.get("cursor"), scope=scope)
            if consumed > len(content):
                raise ValueError("cursor is outside the current memory document")
            end = len(content) - consumed
            start = max(0, end - max_chars)
            page = content[start:end]
            next_cursor = (
                _encode_cursor(offset=consumed + len(page), scope=scope)
                if start > 0
                else None
            )
            return {
                "summary": (
                    f"Loaded {len(page)} of {len(content)} Automation memory "
                    "characters, "
                    "newest page first."
                ),
                "content": page,
                "total_chars": len(content),
                "has_more": next_cursor is not None,
                "next_cursor": next_cursor,
            }
        raise ValueError(f"unsupported automation_query action: {action}")

    def normalize_capability_selection(names: object) -> list[str]:
        return build_automation_capability_catalog(
            catalog_provider()
        ).normalize_enabled(names)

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
            enabled = normalize_capability_selection(
                arguments.get("enabled_tool_names")
            )
            skills = validate_skills(arguments.get("skill_ids"))
            raw_options = arguments.get("options")
            options = dict(raw_options) if isinstance(raw_options, dict) else {}
            runtime_mode = get_runtime_model_profile_id()
            if "mode" not in options and runtime_mode is not None:
                options["mode"] = runtime_mode
            execution_config = {
                "provider": get_runtime_provider(),
                "model": get_runtime_provider_model(),
                "options": options,
                "web_search": arguments.get("web_search") is True,
                "skill_ids": skills,
                "enabled_tool_names": enabled,
            }
            automation = await service.create_automation(
                user_id=user_id,
                name=name,
                instruction=instruction,
                meta=(
                    arguments.get("meta")
                    if isinstance(arguments.get("meta"), dict)
                    else None
                ),
                triggers=apply_schedule_timezone(
                    arguments.get("triggers"),
                    timezone=_require_profile_timezone(),
                ),
                execution_config=execution_config,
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
            if "meta" in arguments:
                changes["meta"] = (
                    arguments.get("meta")
                    if isinstance(arguments.get("meta"), dict)
                    else {}
                )
            if arguments.get("triggers") is not None:
                changes["triggers"] = apply_schedule_timezone(
                    arguments.get("triggers"),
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
                elif "provider" in arguments or "model" in arguments:
                    options = (
                        dict(config.get("options"))
                        if isinstance(config.get("options"), dict)
                        else {}
                    )
                    options.pop("mode", None)
                    config["options"] = options
                if "web_search" in arguments:
                    config["web_search"] = arguments.get("web_search") is True
                if "skill_ids" in arguments:
                    config["skill_ids"] = validate_skills(arguments.get("skill_ids"))
                if "enabled_tool_names" in arguments:
                    enabled = normalize_capability_selection(
                        arguments.get("enabled_tool_names")
                    )
                    config["enabled_tool_names"] = enabled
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

    async def finalize_handler(arguments: dict[str, Any]) -> dict[str, Any]:
        runtime_automation_id = get_runtime_automation_id()
        chat_run_id = get_runtime_run_id()
        if not runtime_automation_id or not chat_run_id:
            raise RuntimeError("Automation can only be finalized by an active attempt")
        runtime_state = get_active_tool_runtime_state()
        if runtime_state is None:
            raise RuntimeError("Automation finalization requires active tool state")
        finalization = AutomationFinalizationDraft.model_validate(
            {
                "title": arguments.get("title"),
                "summary": arguments.get("summary"),
                "body_markdown": arguments.get("body_markdown"),
            }
        )
        bullets = arguments.get("memory_bullets")
        if not isinstance(bullets, list) or any(
            not isinstance(item, str) for item in bullets
        ):
            raise ValueError("memory_bullets must be an array of strings")
        runtime_state.assert_automation_finalization_can_be_submitted()
        attempt = await service.stage_memory_update(
            chat_run_id=chat_run_id,
            bullets=bullets,
        )
        runtime_state.record_automation_finalization(finalization)
        return AutomationFinalizationReceipt(
            summary="Finalized this Automation report and memory update.",
            automation_id=runtime_automation_id,
            attempt_id=str(attempt.id),
            memory_status=attempt.memory_status.value,
            finalization=finalization,
        ).model_dump(mode="json")

    common_properties: dict[str, Any] = {
        "action": {
            "type": "string",
            "enum": [
                "create",
                "update",
                "pause",
                "resume",
                "run_now",
                "reset_memory",
                "delete",
                "mark_reviewed",
            ],
            "description": (
                "create requires name, instruction, triggers, and the complete "
                "enabled_tool_names selection; meta is optional. update requires "
                "automation_id and at least one replacement field. pause, resume, "
                "run_now, reset_memory, and delete require automation_id. "
                "mark_reviewed requires run_id."
            ),
        },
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
        "meta": {
            "type": "object",
            "description": (
                "Optional Automation avatar shown in Overview. When provided, "
                "include a marble avatar definition."
            ),
            "properties": {
                "avatar": {
                    "type": "object",
                    "properties": {
                        "variant": {"type": "string", "enum": ["marble"]},
                        "seed": {"type": "string"},
                        "colors": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "description": "Six-digit hex color including #.",
                            },
                            "minItems": 3,
                            "maxItems": 6,
                        },
                    },
                    "required": ["variant", "seed", "colors"],
                    "additionalProperties": False,
                },
            },
            "required": ["avatar"],
            "additionalProperties": False,
        },
        "triggers": _automation_trigger_schema(),
        "provider": {"type": "string"},
        "model": {"type": "string"},
        "options": {"type": "object", "additionalProperties": True},
        "web_search": {"type": "boolean"},
        "skill_ids": {"type": "array", "items": {"type": "string"}},
        "enabled_tool_names": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The complete per-run capability boundary. First call "
                "automation_query with action=capabilities, then include every "
                "read, analysis, and action tool needed to satisfy the full "
                "instruction. An Automation cannot add tools during a run; "
                "replace this complete list whenever its outcome scope changes."
            ),
        },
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
                        "get",
                        "runs",
                        "memory",
                        "capabilities",
                        "skills",
                    ],
                },
                "automation_id": {"type": "string"},
                "query": {"type": "string"},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": _MAX_QUERY_LIMIT,
                    "default": _DEFAULT_QUERY_LIMIT,
                },
                "max_chars": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": _MAX_MEMORY_PAGE_CHARS,
                    "default": _DEFAULT_MEMORY_PAGE_CHARS,
                    "description": "Page size for action=memory only.",
                },
                "cursor": {
                    "type": "string",
                    "description": (
                        "Opaque next_cursor from the previous call. Keep action, "
                        "automation_id, and query unchanged."
                    ),
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        handler=query_handler,
        description_builder=(
            "Inspect the current user's Automations, their runs and attempt Chats, "
            "memory.md, skills, or executable capability catalog. Use query to "
            "filter list, skills, or capabilities. When has_more is true, continue "
            "with the exact next_cursor and unchanged filters. Query before creating, "
            "updating, or deleting an Automation."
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
            "anyOf": _automation_manage_action_variants(),
            "additionalProperties": False,
        },
        handler=manage_handler,
        description_builder=(
            "Create or manage an Automation after gathering every required detail "
            "and resolving its complete capability set with automation_query. The "
            "enabled tool set is frozen for each run and cannot expand at runtime. "
            "For create, copy the exact version/root trigger AST declared in the "
            "triggers schema; never invent a flat schedule, trigger, or rrule shape. "
            "All actions show a read-only confirmation card before execution. "
            "Automation definitions are already durable structured records: after a "
            "successful mutation, summarize the result and stop. Do not duplicate the "
            "Automation schedule, instruction, or enabled tools with remember."
        ),
        semantics=ToolSemanticsSpec(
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
            open_input_schema_paths=("$.properties.options",),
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
    finalize = ToolDef(
        name=AUTOMATION_FINALIZE_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": AUTOMATION_PUBLICATION_TITLE_MAX_CHARS,
                    "description": AUTOMATION_PUBLICATION_TITLE_DESCRIPTION,
                },
                "summary": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS,
                    "description": AUTOMATION_PUBLICATION_SUMMARY_DESCRIPTION,
                },
                "body_markdown": {
                    "type": "string",
                    "minLength": 1,
                    "description": AUTOMATION_FINALIZATION_BODY_DESCRIPTION,
                },
                "memory_bullets": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 50,
                    "description": (
                        "Concise facts about what this attempt did and learned."
                    ),
                },
            },
            "required": ["title", "summary", "body_markdown", "memory_bullets"],
            "additionalProperties": False,
        },
        handler=finalize_handler,
        description_builder=AUTOMATION_FINALIZE_TOOL_DESCRIPTION,
        semantics=ToolSemanticsSpec(
            is_enabled=_finalize_tool_enabled,
        ),
        results=ToolResultSpec(
            output_schema=AutomationFinalizationReceipt.model_json_schema(),
            validate_output=AutomationFinalizationReceipt.model_validate,
            model_projector=_project_finalization_receipt_for_model,
        ),
        catalog=ToolCatalogSpec(
            namespace="automation",
            contract_version="3",
            permission_class="write",
            resource_claims=(
                ResourceClaim("automation_attempt_finalization", "*", "write"),
            ),
        ),
        permissions=ToolPermissionSpec(check_permissions=_finalize_permission),
        display=ToolDisplaySpec(
            user_facing_name="Automation finalization",
            group="automation",
            capability_kind="action",
            collapse_kind="default",
        ),
    )
    return query, manage, finalize


__all__ = [
    "AUTOMATION_FINALIZE_TOOL_NAME",
    "AUTOMATION_MANAGE_TOOL_NAME",
    "AUTOMATION_QUERY_TOOL_NAME",
    "make_automation_tool_defs",
]
