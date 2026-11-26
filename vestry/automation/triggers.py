"""Validated, provider-neutral Automation trigger expressions."""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from vestry.automation.schedules import InvalidScheduleError, compute_next_run_at
from vestry.predicates import COMPARISONS, comparison_operand

TRIGGER_VERSION = 1
DEFAULT_COALESCE_SECONDS = 300
MAX_TRIGGER_DEPTH = 6
MAX_TRIGGER_CHILDREN = 16
MAX_TRIGGER_WINDOW_SECONDS = 12 * 7 * 24 * 60 * 60

EVENT_TYPES = frozenset(
    {
        "ledger.transaction.created",
        "ledger.transaction.updated",
        "ledger.transaction.deleted",
    }
)
EVENT_FIELDS = {
    "account_id": "string",
    "amount": "number",
    "reporting_amount": "number",
    "category": "string",
    "currency": "string",
    "description": "string",
    "tags": "tags",
    "transaction_type": "string",
}
EVENT_OPERATORS = {
    "number": (*COMPARISONS, "in"),
    "string": ("eq", "ne", "contains", "in"),
    "tags": ("eq", "ne", "contains", "in"),
}
_WEEKDAY_LABELS = (
    "Sundays",
    "Mondays",
    "Tuesdays",
    "Wednesdays",
    "Thursdays",
    "Fridays",
    "Saturdays",
)
_MONTH_LABELS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


class InvalidTriggerError(ValueError):
    """Raised when a trigger expression cannot be evaluated deterministically."""


@dataclass(frozen=True, slots=True)
class TriggerHistoryRequirements:
    """Minimal persisted event history needed to evaluate one trigger."""

    event_types: frozenset[str]
    lookback_seconds: int

    @property
    def requires_history(self) -> bool:
        return self.lookback_seconds > 0


def _validate_window_seconds(value: object, *, label: str) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 1 <= value <= MAX_TRIGGER_WINDOW_SECONDS
    ):
        raise InvalidTriggerError(
            f"{label} window_seconds must be between 1 and {MAX_TRIGGER_WINDOW_SECONDS}"
        )
    return value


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
            node["window_seconds"] = _validate_window_seconds(
                node.get("window_seconds"),
                label="trigger and group",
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
        if (
            isinstance(coalesce, bool)
            or not isinstance(coalesce, int)
            or not 0 <= coalesce <= 86400
        ):
            raise InvalidTriggerError("coalesce_seconds must be between 0 and 86400")
        node["coalesce_seconds"] = coalesce
        _validate_condition(condition, depth=1)
        return
    raise InvalidTriggerError("trigger node must be a group, schedule, or event")


def event_operand(kind, operator, value):
    if operator not in EVENT_OPERATORS[kind]:
        raise InvalidTriggerError(
            f"unsupported condition operator {operator!r} for {kind}"
        )
    try:
        if kind == "tags" and operator in {"eq", "ne"} and isinstance(value, str):
            value = [value]
        return comparison_operand(operator, value, kind)
    except ValueError as exc:
        raise InvalidTriggerError(str(exc)) from exc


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
    if op == "compare":
        if node.get("field") not in EVENT_FIELDS:
            raise InvalidTriggerError("unsupported transaction field")
        if "value" not in node:
            raise InvalidTriggerError("compare condition requires value")
        kind = EVENT_FIELDS[node["field"]]
        bound = event_operand(kind, operator, node["value"])
        if kind == "tags":
            node["value"] = bound
        return
    if op == "aggregate":
        function = node.get("function")
        if function not in {"count", "sum"}:
            raise InvalidTriggerError("aggregate function must be count or sum")
        node["window_seconds"] = _validate_window_seconds(
            node.get("window_seconds"),
            label="aggregate",
        )
        if function == "sum" and node.get("field") not in {
            "amount",
            "reporting_amount",
        }:
            raise InvalidTriggerError("sum aggregate only supports amount")
        if function == "sum":
            node["field"] = "reporting_amount"
        if "value" not in node:
            raise InvalidTriggerError("aggregate condition requires value")
        event_operand("number", operator, node["value"])
        return
    raise InvalidTriggerError("condition must be compare, aggregate, and, or")


def walk_nodes(root: dict[str, Any]):
    """Walk a trigger tree or a condition tree in authored order."""
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        children = node.get("children")
        if isinstance(children, list):
            pending.extend(
                child for child in reversed(children) if isinstance(child, dict)
            )


def iter_schedule_nodes(expression: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        node
        for node in walk_nodes(expression["root"])
        if node.get("kind") == "schedule"
    ]


def iter_event_nodes(expression: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        node for node in walk_nodes(expression["root"]) if node.get("kind") == "event"
    ]


def trigger_history_requirements(
    expression: dict[str, Any],
) -> TriggerHistoryRequirements:
    """Read the event types and bounded lookback needed for a stored trigger."""
    event_types = set()
    lookback = 0
    for node in walk_nodes(expression["root"]):
        if node.get("op") == "and":
            lookback = max(
                lookback,
                _validate_window_seconds(
                    node.get("window_seconds"), label="trigger and group"
                ),
            )
        if node.get("kind") == "event":
            event_types.add(node["event_type"])
            for condition in walk_nodes(node["condition"]):
                if condition.get("op") == "aggregate":
                    lookback = max(
                        lookback,
                        _validate_window_seconds(
                            condition.get("window_seconds"), label="aggregate"
                        ),
                    )
    return TriggerHistoryRequirements(frozenset(event_types), lookback)


def apply_schedule_timezone(
    expression: object,
    *,
    timezone: str,
) -> dict[str, Any]:
    """Return a trigger expression whose schedule leaves use the profile timezone.

    Schedule timezones are a persisted projection used by the scheduler, not an
    independently configurable preference. External callers must not be able to
    create a second timezone source beside the user's saved profile setting.
    """
    if (
        not isinstance(expression, dict)
        or expression.get("version") != TRIGGER_VERSION
        or not isinstance(expression.get("root"), dict)
    ):
        raise InvalidTriggerError("expected a version 1 trigger expression with a root")

    normalized = deepcopy(expression)
    for node in iter_schedule_nodes(normalized):
        schedule = node.get("schedule")
        if isinstance(schedule, dict):
            schedule["timezone"] = timezone
    return normalized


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
            condition["value"] = marker.group(1).strip(" ,。\uff0c")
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
    def describe_duration(seconds: int) -> str:
        for unit_seconds, singular in (
            (86_400, "day"),
            (3_600, "hour"),
            (60, "minute"),
        ):
            if seconds % unit_seconds == 0:
                value = seconds // unit_seconds
                suffix = "" if value == 1 else "s"
                return f"{value} {singular}{suffix}"
        return f"{seconds} seconds"

    def describe_cron(expression: str) -> str:
        fields = expression.split()
        if len(fields) != 5:
            return f"Custom schedule · {expression}"
        minute, hour, day_of_month, month, day_of_week = fields
        if (
            minute.startswith("*/")
            and minute[2:].isdigit()
            and hour == day_of_month == month == "*"
        ):
            return f"Every {minute[2:]} minutes"
        if hour == "*" and minute.isdigit() and day_of_month == month == "*":
            return f"Hourly at :{int(minute):02d}"
        if not minute.isdigit() or not hour.isdigit():
            return f"Custom schedule · {expression}"
        minute_number = int(minute)
        hour_number = int(hour)
        if not 0 <= minute_number <= 59 or not 0 <= hour_number <= 23:
            return f"Custom schedule · {expression}"
        suffix = "AM" if hour_number < 12 else "PM"
        clock_hour = hour_number % 12 or 12
        clock = f"{clock_hour}:{minute_number:02d} {suffix}"
        if day_of_month == month == "*":
            if day_of_week == "*":
                return f"Daily at {clock}"
            if day_of_week == "1-5":
                return f"Weekdays at {clock}"
            if day_of_week in {"0,6", "6,0"}:
                return f"Weekends at {clock}"
            days: list[str] = []
            for raw_day in day_of_week.split(","):
                if not raw_day.isdigit():
                    return f"Custom schedule · {expression}"
                day = int(raw_day)
                day = 0 if day == 7 else day
                if not 0 <= day < len(_WEEKDAY_LABELS):
                    return f"Custom schedule · {expression}"
                days.append(_WEEKDAY_LABELS[day])
            return f"{', '.join(days)} at {clock}"
        if not day_of_month.isdigit() or day_of_week != "*":
            return f"Custom schedule · {expression}"
        if month == "*":
            return f"Monthly on day {int(day_of_month)} at {clock}"
        if not month.isdigit() or not 1 <= int(month) <= 12:
            return f"Custom schedule · {expression}"
        return (
            f"Yearly on {_MONTH_LABELS[int(month) - 1]} {int(day_of_month)} at {clock}"
        )

    def describe_condition(node: dict[str, Any]) -> str:
        op = node.get("op")
        if op in {"and", "or"}:
            joiner = " and " if op == "and" else " or "
            return (
                "("
                + joiner.join(describe_condition(child) for child in node["children"])
                + ")"
            )
        field = str(node.get("field") or "").replace("_", " ")
        operator = str(node["operator"]).replace("_", " ")
        value = str(node.get("value"))
        if op == "aggregate":
            function = str(node["function"])
            subject = f" of {field}" if field else ""
            return (
                f"{function}{subject} over "
                f"{describe_duration(int(node['window_seconds']))} "
                f"{operator} {value}"
            )
        return f"{field} {operator} {value}"

    def describe(node: dict[str, Any]) -> str:
        op = node.get("op")
        if op in {"and", "or"}:
            joiner = " AND " if op == "and" else " OR "
            body = joiner.join(describe(child) for child in node["children"])
            window = node.get("window_seconds")
            return f"({body})" + (
                f" within {describe_duration(int(window))}" if window else ""
            )
        if node.get("kind") == "schedule":
            schedule = node["schedule"]
            if schedule["kind"] == "once":
                return f"Once at {schedule['run_at']} ({schedule['timezone']})"
            if schedule["kind"] == "interval":
                every = int(schedule["every"])
                unit = str(schedule["unit"])
                unit_label = unit if every == 1 else f"{unit}s"
                days_of_week = schedule.get("days_of_week")
                hour, minute = (
                    int(field) for field in str(schedule["local_time"]).split(":")
                )
                suffix = "AM" if hour < 12 else "PM"
                clock = f"{hour % 12 or 12}:{minute:02d} {suffix}"
                if unit == "week" and isinstance(days_of_week, list):
                    selected_days = [
                        _WEEKDAY_LABELS[int(day)]
                        for day in days_of_week
                        if isinstance(day, int) and 0 <= day < len(_WEEKDAY_LABELS)
                    ]
                    if set(days_of_week) == {1, 2, 3, 4, 5}:
                        day_label = "weekdays"
                    elif set(days_of_week) == {0, 6}:
                        day_label = "weekends"
                    else:
                        day_label = ", ".join(selected_days)
                    if every == 1:
                        return (
                            f"{day_label.capitalize()} at {clock} "
                            f"({schedule['timezone']})"
                        )
                    return (
                        f"Every {every} weeks on {day_label} at {clock} "
                        f"({schedule['timezone']})"
                    )
                return f"Every {every} {unit_label} at {clock} ({schedule['timezone']})"
            return f"{describe_cron(schedule['expression'])} ({schedule['timezone']})"
        event_label = str(node["event_type"]).removeprefix("ledger.").replace(".", " ")
        condition = describe_condition(node["condition"])
        return f"{event_label.capitalize()} when {condition}"

    return describe(expression["root"])


__all__ = [
    "DEFAULT_COALESCE_SECONDS",
    "EVENT_FIELDS",
    "EVENT_TYPES",
    "MAX_TRIGGER_WINDOW_SECONDS",
    "InvalidTriggerError",
    "TriggerHistoryRequirements",
    "compile_trigger_description",
    "compute_next_schedule_match",
    "describe_trigger_expression",
    "iter_event_nodes",
    "iter_schedule_nodes",
    "schedule_trigger",
    "trigger_history_requirements",
    "validate_trigger_expression",
]
