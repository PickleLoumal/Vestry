"""Generic Automation domain events, matching, and FactRow snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from vestry.automation.schedules import compute_next_run_at


@dataclass(frozen=True, slots=True)
class AutomationDomainEvent:
    id: UUID
    user_id: str
    event_type: str
    source_ref: str
    occurred_at: datetime
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class EventTriggerMatch:
    event_ids: tuple[str, ...]
    facts: tuple[dict[str, Any], ...]
    reporting_total: Decimal


def _decimal(value: object) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _compare(actual: object, operator: str, expected: object) -> bool:
    if operator == "eq":
        return actual == expected
    if operator == "ne":
        return actual != expected
    if operator == "contains":
        return str(expected).casefold() in str(actual).casefold()
    if operator == "in":
        return isinstance(expected, list) and actual in expected
    left, right = _decimal(actual), _decimal(expected)
    return {
        "gt": left > right,
        "gte": left >= right,
        "lt": left < right,
        "lte": left <= right,
    }.get(operator, False)


def _condition_matches(
    node: dict[str, Any],
    *,
    current: AutomationDomainEvent,
    history: list[AutomationDomainEvent],
) -> bool:
    op = node.get("op")
    if op in {"and", "or"}:
        results = [
            _condition_matches(child, current=current, history=history)
            for child in node.get("children", [])
            if isinstance(child, dict)
        ]
        return all(results) if op == "and" else any(results)
    if op == "compare":
        return _compare(
            current.payload.get(str(node.get("field"))),
            str(node.get("operator")),
            node.get("value"),
        )
    if op == "aggregate":
        window = timedelta(seconds=int(node.get("window_seconds", 0)))
        candidates = [
            event
            for event in history
            if event.event_type == current.event_type
            and current.occurred_at - window <= event.occurred_at <= current.occurred_at
        ]
        if node.get("function") == "count":
            actual: object = len(candidates)
        else:
            field = str(node.get("field"))
            actual = sum(
                (_decimal(event.payload.get(field)) for event in candidates), Decimal()
            )
        return _compare(actual, str(node.get("operator")), node.get("value"))
    return False


def _fact(event: AutomationDomainEvent, *, order: int) -> dict[str, Any]:
    amount = _decimal(event.payload.get("reporting_amount"))
    currency = str(event.payload.get("reporting_currency") or "") or None
    description = str(event.payload.get("description") or "Transaction")
    return {
        "id": f"evt_{event.id.hex}",
        "source": "quant",
        "kind": "metric",
        "label": description,
        "numeric_value": float(amount),
        "display_value": f"{currency + ' ' if currency else ''}{amount:,.2f}",
        "unit": None,
        "currency": currency,
        "query_timestamp": event.occurred_at.isoformat(),
        "tool_name": None,
        "api_endpoint": event.event_type,
        "field_path": "reporting_amount",
        "raw_fields": ["reporting_amount", "description", "category"],
        "url": None,
        "calculation_method": None,
        "confidence": 1.0,
        "fact_scope": "user_financial",
        "group": "Automation trigger",
        "metadata": {
            "event_id": str(event.id),
            "event_type": event.event_type,
            "transaction_ref": event.source_ref,
            "category": event.payload.get("category"),
        },
        "display_order": order,
    }


def match_event_trigger(
    trigger: dict[str, Any],
    *,
    current: AutomationDomainEvent,
    history: list[AutomationDomainEvent],
) -> EventTriggerMatch | None:
    if (
        trigger.get("kind") != "event"
        or trigger.get("event_type") != current.event_type
    ):
        return None
    condition = trigger.get("condition")
    if not isinstance(condition, dict) or not _condition_matches(
        condition, current=current, history=history
    ):
        return None
    windows = [
        int(node.get("window_seconds", 0))
        for node in _walk(condition)
        if node.get("op") == "aggregate"
    ]
    max_window = max(windows, default=0)
    floor = current.occurred_at - timedelta(seconds=max_window)
    matched = (
        [current]
        if max_window == 0
        else [
            event
            for event in history
            if event.event_type == current.event_type
            and floor <= event.occurred_at <= current.occurred_at
        ]
    )
    return EventTriggerMatch(
        event_ids=tuple(str(event.id) for event in matched),
        facts=tuple(
            _fact(event, order=index) for index, event in enumerate(matched, 1)
        ),
        reporting_total=sum(
            (_decimal(event.payload.get("reporting_amount")) for event in matched),
            Decimal(),
        ),
    )


def match_trigger_expression(
    expression: dict[str, Any],
    *,
    current: AutomationDomainEvent,
    history: list[AutomationDomainEvent],
) -> EventTriggerMatch | None:
    """Evaluate nested schedule/event AND/OR groups on an incoming event."""

    def evaluate(
        node: dict[str, Any],
        *,
        group_window_seconds: int | None = None,
    ) -> EventTriggerMatch | None:
        kind = node.get("kind")
        if kind == "event":
            candidates = [
                event
                for event in history
                if event.event_type == node.get("event_type")
                and (
                    group_window_seconds is None
                    or current.occurred_at - timedelta(seconds=group_window_seconds)
                    <= event.occurred_at
                    <= current.occurred_at
                )
            ]
            for candidate in reversed(candidates):
                matched = match_event_trigger(node, current=candidate, history=history)
                if matched is not None:
                    return matched
            return None
        if kind == "schedule":
            if group_window_seconds is None:
                return None
            floor = current.occurred_at - timedelta(seconds=group_window_seconds)
            candidate = compute_next_run_at(
                node["schedule"], after=floor - timedelta(seconds=1)
            )
            if candidate is None or candidate > current.occurred_at:
                return None
            return EventTriggerMatch(event_ids=(), facts=(), reporting_total=Decimal())
        op = node.get("op")
        if op not in {"and", "or"}:
            return None
        window = (
            int(node.get("window_seconds", 0)) if op == "and" else group_window_seconds
        )
        matches = [
            evaluate(child, group_window_seconds=window or None)
            for child in node.get("children", [])
            if isinstance(child, dict)
        ]
        selected = [match for match in matches if match is not None]
        if (op == "and" and len(selected) != len(matches)) or (
            op == "or" and not selected
        ):
            return None
        unique_facts: dict[str, dict[str, Any]] = {}
        event_ids: list[str] = []
        for match in selected:
            for event_id in match.event_ids:
                if event_id not in event_ids:
                    event_ids.append(event_id)
            for fact in match.facts:
                unique_facts[str(fact["id"])] = fact
        return EventTriggerMatch(
            event_ids=tuple(event_ids),
            facts=tuple(unique_facts.values()),
            reporting_total=sum(
                (_decimal(fact.get("numeric_value")) for fact in unique_facts.values()),
                Decimal(),
            ),
        )

    return evaluate(expression["root"])


def match_schedule_trigger_expression(
    expression: dict[str, Any],
    *,
    scheduled_at: datetime,
    history: list[AutomationDomainEvent],
) -> EventTriggerMatch | None:
    """Evaluate the same trigger AST when a schedule leaf is the arrival."""

    def evaluate(
        node: dict[str, Any],
        *,
        group_window_seconds: int | None = None,
    ) -> EventTriggerMatch | None:
        if node.get("kind") == "schedule":
            candidate = compute_next_run_at(
                node["schedule"], after=scheduled_at - timedelta(seconds=1)
            )
            if candidate is None or candidate > scheduled_at:
                return None
            return EventTriggerMatch(event_ids=(), facts=(), reporting_total=Decimal())
        if node.get("kind") == "event":
            if group_window_seconds is None:
                return None
            floor = scheduled_at - timedelta(seconds=group_window_seconds)
            candidates = [
                event
                for event in history
                if event.event_type == node.get("event_type")
                and floor <= event.occurred_at <= scheduled_at
            ]
            for candidate in reversed(candidates):
                matched = match_event_trigger(node, current=candidate, history=history)
                if matched is not None:
                    return matched
            return None
        op = node.get("op")
        if op not in {"and", "or"}:
            return None
        window = (
            int(node.get("window_seconds", 0)) if op == "and" else group_window_seconds
        )
        matches = [
            evaluate(child, group_window_seconds=window or None)
            for child in node.get("children", [])
            if isinstance(child, dict)
        ]
        selected = [match for match in matches if match is not None]
        if (op == "and" and len(selected) != len(matches)) or (
            op == "or" and not selected
        ):
            return None
        if op == "or":
            schedule_only = next(
                (match for match in selected if not match.event_ids),
                None,
            )
            if schedule_only is not None:
                return schedule_only
        return _merge_matches(selected)

    return evaluate(expression["root"])


def _merge_matches(matches: list[EventTriggerMatch]) -> EventTriggerMatch:
    unique_facts: dict[str, dict[str, Any]] = {}
    event_ids: list[str] = []
    for match in matches:
        for event_id in match.event_ids:
            if event_id not in event_ids:
                event_ids.append(event_id)
        for fact in match.facts:
            unique_facts[str(fact["id"])] = fact
    return EventTriggerMatch(
        event_ids=tuple(event_ids),
        facts=tuple(unique_facts.values()),
        reporting_total=sum(
            (_decimal(fact.get("numeric_value")) for fact in unique_facts.values()),
            Decimal(),
        ),
    )


def _walk(node: dict[str, Any]):
    yield node
    for child in node.get("children", []):
        if isinstance(child, dict):
            yield from _walk(child)


__all__ = [
    "AutomationDomainEvent",
    "EventTriggerMatch",
    "match_event_trigger",
    "match_schedule_trigger_expression",
    "match_trigger_expression",
]
