"""Validated, provider-neutral Automation trigger expressions."""

from __future__ import annotations

import re
from copy import deepcopy
from datetime import datetime
from typing import Any

from vestry.automation.schedules import InvalidScheduleError, compute_next_run_at

TRIGGER_VERSION = 1
DEFAULT_COALESCE_SECONDS = 300
MAX_TRIGGER_DEPTH = 6
MAX_TRIGGER_CHILDREN = 16

EVENT_TYPES = frozenset(
    {
        "ledger.transaction.created",
        "ledger.transaction.updated",
        "ledger.transaction.deleted",
    }
)
EVENT_FIELDS = frozenset(
    {
        "account_id",
        "amount",
        "reporting_amount",
        "category",
        "currency",
        "description",
        "tags",
        "transaction_type",
    }
)
COMPARE_OPERATORS = frozenset({"eq", "ne", "gt", "gte", "lt", "lte", "contains", "in"})


class InvalidTriggerError(ValueError):
    """Raised when a trigger expression cannot be evaluated deterministically."""


def schedule_trigger(schedule: dict[str, Any]) -> dict[str, Any]:
    """Wrap one schedule leaf as the canonical trigger expression."""
    return {
        "version": TRIGGER_VERSION,
        "root": {"kind": "schedule", "schedule": dict(schedule)},
    }


def validate_trigger_expression(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InvalidTriggerError("triggers must be an object")
    if value.get("version") != TRIGGER_VERSION:
        raise InvalidTriggerError(f"triggers.version must be {TRIGGER_VERSION}")
    root = value.get("root")
    if not isinstance(root, dict):
        raise InvalidTriggerError("triggers.root is required")
    normalized = deepcopy(value)
    _validate_trigger_node(normalized["root"], depth=1)
    return normalized


def _validate_trigger_node(node: dict[str, Any], *, depth: int) -> None:
    if depth > MAX_TRIGGER_DEPTH:
        raise InvalidTriggerError("trigger expression is too deeply nested")
    op = node.get("op")
    if op in {"and", "or"}:
        children = node.get("children")
        if not isinstance(children, list) or len(children) < 2:
            raise InvalidTriggerError(f"trigger {op} requires at least two children")
        if len(children) > MAX_TRIGGER_CHILDREN:
            raise InvalidTriggerError("trigger group has too many children")
        if op == "and":
            window = node.get("window_seconds")
            if not isinstance(window, int) or window <= 0:
                raise InvalidTriggerError(
                    "trigger and group requires a positive window_seconds"
                )
        for child in children:
            if not isinstance(child, dict):
                raise InvalidTriggerError("trigger children must be objects")
            _validate_trigger_node(child, depth=depth + 1)
        return
    kind = node.get("kind")
    if kind == "schedule":
        schedule = node.get("schedule")
        if not isinstance(schedule, dict):
            raise InvalidTriggerError("schedule trigger requires schedule")
        try:
            compute_next_run_at(schedule, after=datetime.now().astimezone())
        except InvalidScheduleError as exc:
            raise InvalidTriggerError(str(exc)) from exc
        return
    if kind == "event":
        if node.get("event_type") not in EVENT_TYPES:
            raise InvalidTriggerError("unsupported event_type")
        condition = node.get("condition")
        if not isinstance(condition, dict):
            raise InvalidTriggerError("event trigger requires condition")
        coalesce = node.get("coalesce_seconds", DEFAULT_COALESCE_SECONDS)
        if not isinstance(coalesce, int) or not 0 <= coalesce <= 86400:
            raise InvalidTriggerError("coalesce_seconds must be between 0 and 86400")
        node["coalesce_seconds"] = coalesce
        _validate_condition(condition, depth=1)
        return
    raise InvalidTriggerError("trigger node must be a group, schedule, or event")


def _validate_condition(node: dict[str, Any], *, depth: int) -> None:
    if depth > MAX_TRIGGER_DEPTH:
        raise InvalidTriggerError("event condition is too deeply nested")
    op = node.get("op")
    if op in {"and", "or"}:
        children = node.get("children")
        if not isinstance(children, list) or len(children) < 2:
            raise InvalidTriggerError(f"condition {op} requires at least two children")
        if len(children) > MAX_TRIGGER_CHILDREN:
            raise InvalidTriggerError("condition group has too many children")
        for child in children:
            if not isinstance(child, dict):
                raise InvalidTriggerError("condition children must be objects")
            _validate_condition(child, depth=depth + 1)
        return
    operator = node.get("operator")
    if operator not in COMPARE_OPERATORS:
        raise InvalidTriggerError("unsupported condition operator")
    if op == "compare":
        if node.get("field") not in EVENT_FIELDS:
            raise InvalidTriggerError("unsupported transaction field")
        if "value" not in node:
            raise InvalidTriggerError("compare condition requires value")
        return
    if op == "aggregate":
        function = node.get("function")
        if function not in {"count", "sum"}:
            raise InvalidTriggerError("aggregate function must be count or sum")
        window = node.get("window_seconds")
        if not isinstance(window, int) or window <= 0:
            raise InvalidTriggerError("aggregate requires a positive window_seconds")
        if function == "sum" and node.get("field") not in {
            "amount",
            "reporting_amount",
        }:
            raise InvalidTriggerError("sum aggregate only supports amount")
        if function == "sum":
            node["field"] = "reporting_amount"
        if "value" not in node:
            raise InvalidTriggerError("aggregate condition requires value")
        return
    raise InvalidTriggerError("condition must be compare, aggregate, and, or")


def iter_schedule_nodes(expression: dict[str, Any]) -> list[dict[str, Any]]:
    schedules: list[dict[str, Any]] = []

    def visit(node: dict[str, Any]) -> None:
        if node.get("kind") == "schedule":
            schedules.append(node)
        for child in node.get("children", []):
            if isinstance(child, dict):
                visit(child)

    visit(expression["root"])
    return schedules


def iter_event_nodes(expression: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []

    def visit(node: dict[str, Any]) -> None:
        if node.get("kind") == "event":
            events.append(node)
        for child in node.get("children", []):
            if isinstance(child, dict):
                visit(child)

    visit(expression["root"])
    return events


def apply_schedule_timezone(
    expression: dict[str, Any],
    *,
    timezone: str,
) -> dict[str, Any]:
    """Return a trigger expression whose schedule leaves use the profile timezone.

    Schedule timezones are a persisted projection used by the scheduler, not an
    independently configurable preference. External callers must not be able to
    create a second timezone source beside the user's saved profile setting.
    """
    normalized = deepcopy(expression)
    for node in iter_schedule_nodes(normalized):
        node["schedule"]["timezone"] = timezone
    return validate_trigger_expression(normalized)


def compute_next_schedule_match(
    expression: dict[str, Any],
    *,
    after: datetime,
) -> datetime | None:
    candidates = [
        compute_next_run_at(node["schedule"], after=after)
        for node in iter_schedule_nodes(expression)
    ]
    return min(
        (candidate for candidate in candidates if candidate is not None), default=None
    )


def compile_trigger_description(
    description: str,
    *,
    timezone: str,
) -> dict[str, Any]:
    """Compile a small, deterministic natural-language trigger vocabulary.

    This compiler intentionally emits only the restricted public AST. Richer AI
    creation flows may produce that same AST directly, then pass it through
    :func:`validate_trigger_expression` before presenting a confirmation card.
    """
    text = " ".join(description.strip().split())
    if not text:
        raise InvalidTriggerError("trigger description is required")

    transaction_words = ("transaction", "交易", "消费", "支出")
    if any(word in text.lower() for word in transaction_words):
        event_type = "ledger.transaction.created"
        lowered = text.lower()
        if "updated" in lowered or "更新" in text or "修改" in text:
            event_type = "ledger.transaction.updated"
        elif "deleted" in lowered or "删除" in text:
            event_type = "ledger.transaction.deleted"

        condition: dict[str, Any] = {
            "op": "compare",
            "field": "description",
            "operator": "contains",
            "value": "",
        }
        marker = re.search(
            r"(?:出现|新增|create(?:d)?|after)\s+(.+?)\s+(?:transaction|交易|之后)",
            text,
            flags=re.IGNORECASE,
        )
        if marker:
            condition["value"] = marker.group(1).strip(" ,。\uFF0C")
        else:
            condition = {
                "op": "compare",
                "field": "description",
                "operator": "ne",
                "value": "",
            }
        return validate_trigger_expression(
            {
                "version": TRIGGER_VERSION,
                "root": {
                    "kind": "event",
                    "event_type": event_type,
                    "condition": condition,
                    "coalesce_seconds": DEFAULT_COALESCE_SECONDS,
                },
            }
        )

    time_match = re.search(r"(?:每天|daily).*?(\d{1,2})(?::(\d{2}))?", text, re.I)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        if hour > 23 or minute > 59:
            raise InvalidTriggerError("schedule time is invalid")
        return validate_trigger_expression(
            schedule_trigger(
                {
                    "kind": "cron",
                    "expression": f"{minute} {hour} * * *",
                    "timezone": timezone,
                }
            )
        )
    raise InvalidTriggerError(
        "could not compile trigger; describe a daily time or a transaction event"
    )


def describe_trigger_expression(expression: dict[str, Any]) -> str:
    validated = validate_trigger_expression(expression)

    def describe(node: dict[str, Any]) -> str:
        op = node.get("op")
        if op in {"and", "or"}:
            joiner = " AND " if op == "and" else " OR "
            body = joiner.join(describe(child) for child in node["children"])
            window = node.get("window_seconds")
            return f"({body})" + (f" within {window}s" if window else "")
        if node.get("kind") == "schedule":
            schedule = node["schedule"]
            if schedule["kind"] == "once":
                return f"Once at {schedule['run_at']} ({schedule['timezone']})"
            return f"Cron {schedule['expression']} ({schedule['timezone']})"
        condition = node["condition"]
        if condition.get("op") == "compare":
            detail = (
                f"{condition['field']} {condition['operator']} "
                f"{condition.get('value')!s}"
            )
        else:
            detail = "matching event conditions"
        return f"{node['event_type']}: {detail}"

    return describe(validated["root"])


__all__ = [
    "DEFAULT_COALESCE_SECONDS",
    "EVENT_FIELDS",
    "EVENT_TYPES",
    "InvalidTriggerError",
    "compile_trigger_description",
    "compute_next_schedule_match",
    "describe_trigger_expression",
    "iter_event_nodes",
    "iter_schedule_nodes",
    "schedule_trigger",
    "validate_trigger_expression",
]
