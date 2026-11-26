"""Generic automation domain events and trigger matching."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.automation.schedules import compute_next_run_at
from vestry.automation.triggers import EVENT_FIELDS, event_operand, walk_nodes
from vestry.predicates import COMPARISONS, comparison_operand, finite_decimal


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
    evidence_observations: tuple[EvidenceObservation, ...]
    reporting_total: Decimal


def _optional_decimal(value):
    try:
        return finite_decimal(value)
    except ValueError:
        return None


def _compare(actual, operator, expected, kind):
    try:
        right = event_operand(kind, operator, expected)
        left = comparison_operand("eq", actual, kind)
    except ValueError:
        # Previously stored rules and incoming events may have invalid operands.
        return False
    if operator == "in":
        return left in right
    if operator == "contains":
        if isinstance(left, list):
            return any(tag.casefold() == right.casefold() for tag in left)
        return isinstance(left, str) and right.casefold() in left.casefold()
    if (left is None or right is None) and operator not in {"eq", "ne"}:
        return False
    return COMPARISONS[operator](left, right)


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
        field = node.get("field")
        if field not in EVENT_FIELDS:
            return False
        return _compare(
            current.payload.get(field),
            str(node.get("operator")),
            node.get("value"),
            EVENT_FIELDS[field],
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
            try:
                actual = sum(
                    (finite_decimal(event.payload.get(field)) for event in candidates),
                    Decimal(),
                )
            except ValueError:
                return False
        return _compare(actual, str(node.get("operator")), node.get("value"), "number")
    return False


def _evidence_observation(event: AutomationDomainEvent) -> EvidenceObservation:
    amount = _optional_decimal(event.payload.get("reporting_amount"))
    currency = (
        str(event.payload.get("reporting_currency") or "").upper() or None
        if amount is not None
        else None
    )
    description = str(event.payload.get("description") or "Transaction")
    display_value = (
        f"{currency + ' ' if currency else ''}{amount:,.2f}"
        if amount is not None
        else description
    )
    locator = (
        f"events[id={event.id}].payload.reporting_amount"
        if amount is not None
        else f"events[id={event.id}].payload"
    )
    return EvidenceObservation(
        source="ledger",
        kind="metric",
        label=description,
        numeric_value=amount,
        display_value=display_value,
        unit="currency" if currency is not None else None,
        currency=currency,
        captured_at=event.occurred_at.isoformat(),
        api_endpoint=event.event_type,
        locator=locator,
        raw_fields=("reporting_amount", "description", "category"),
        confidence=1.0,
        scope="user_financial",
        group="Automation trigger",
        metadata={
            "event_id": str(event.id),
            "event_type": event.event_type,
            "transaction_ref": event.source_ref,
            "category": event.payload.get("category"),
        },
    )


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
        for node in walk_nodes(condition)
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
    observations = tuple(_evidence_observation(event) for event in matched)
    return EventTriggerMatch(
        event_ids=tuple(str(event.id) for event in matched),
        evidence_observations=observations,
        reporting_total=sum(
            (
                obs.numeric_value
                for obs in observations
                if obs.numeric_value is not None
            ),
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
            return EventTriggerMatch(
                event_ids=(),
                evidence_observations=(),
                reporting_total=Decimal(),
            )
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
        unique_observations: dict[str, EvidenceObservation] = {}
        event_ids: list[str] = []
        for match in selected:
            for event_id in match.event_ids:
                if event_id not in event_ids:
                    event_ids.append(event_id)
            for observation in match.evidence_observations:
                unique_observations[_observation_event_id(observation)] = observation
        return EventTriggerMatch(
            event_ids=tuple(event_ids),
            evidence_observations=tuple(unique_observations.values()),
            reporting_total=sum(
                (
                    observation.numeric_value or Decimal()
                    for observation in unique_observations.values()
                ),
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
            return EventTriggerMatch(
                event_ids=(),
                evidence_observations=(),
                reporting_total=Decimal(),
            )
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
    unique_observations: dict[str, EvidenceObservation] = {}
    event_ids: list[str] = []
    for match in matches:
        for event_id in match.event_ids:
            if event_id not in event_ids:
                event_ids.append(event_id)
        for observation in match.evidence_observations:
            unique_observations[_observation_event_id(observation)] = observation
    return EventTriggerMatch(
        event_ids=tuple(event_ids),
        evidence_observations=tuple(unique_observations.values()),
        reporting_total=sum(
            (
                observation.numeric_value or Decimal()
                for observation in unique_observations.values()
            ),
            Decimal(),
        ),
    )


def _observation_event_id(observation: EvidenceObservation) -> str:
    metadata = observation.metadata or {}
    event_id = metadata.get("event_id")
    if not isinstance(event_id, str) or not event_id:
        raise ValueError("Automation trigger evidence requires metadata.event_id")
    return event_id


__all__ = [
    "AutomationDomainEvent",
    "EventTriggerMatch",
    "match_event_trigger",
    "match_schedule_trigger_expression",
    "match_trigger_expression",
]
