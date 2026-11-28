from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

import pytest

from vestry.automation.events import (
    AutomationDomainEvent,
    match_event_trigger,
    match_schedule_trigger_expression,
)
from vestry.automation.triggers import (
    InvalidTriggerError,
    describe_trigger_expression,
    trigger_history_requirements,
    validate_trigger_expression,
)


def transaction_event(*, event_id: str, amount: str, occurred_at: datetime):
    return AutomationDomainEvent(
        id=UUID(event_id),
        user_id="user-1",
        event_type="ledger.transaction.created",
        source_ref=f"transaction:{event_id}",
        occurred_at=occurred_at,
        payload={
            "description": "Cafe",
            "category": "Dining",
            "reporting_amount": amount,
            "reporting_currency": "HKD",
        },
    )


def test_transaction_event_trigger_emits_strict_evidence_observations() -> None:
    now = datetime(2026, 7, 10, 12, 0, tzinfo=timezone.utc)
    events = [
        transaction_event(
            event_id=f"00000000-0000-0000-0000-0000000009{index:02d}",
            amount=amount,
            occurred_at=now - timedelta(minutes=3 - index),
        )
        for index, amount in enumerate(("400", "350", "300"), start=1)
    ]
    trigger = {
        "kind": "event",
        "event_type": "ledger.transaction.created",
        "condition": {
            "op": "and",
            "children": [
                {
                    "op": "compare",
                    "field": "category",
                    "operator": "eq",
                    "value": "Dining",
                },
                {
                    "op": "aggregate",
                    "function": "count",
                    "window_seconds": 3600,
                    "operator": "gte",
                    "value": 3,
                },
                {
                    "op": "aggregate",
                    "function": "sum",
                    "field": "reporting_amount",
                    "window_seconds": 3600,
                    "operator": "gt",
                    "value": 1000,
                },
            ],
        },
        "coalesce_seconds": 300,
    }

    matched = match_event_trigger(trigger, current=events[-1], history=events)

    assert matched is not None
    assert matched.reporting_total == Decimal("1050")
    assert matched.event_ids == tuple(str(event.id) for event in events)
    assert len(matched.evidence_observations) == 3
    first = matched.evidence_observations[0]
    assert first.numeric_value == Decimal("400")
    assert first.currency == "HKD"
    assert first.scope == "user_financial"
    assert first.locator.endswith(".payload.reporting_amount")
    assert first.metadata is not None
    assert str(first.metadata["transaction_ref"]).startswith("transaction:")


def test_schedule_arrival_can_complete_windowed_schedule_and_event() -> None:
    event = transaction_event(
        event_id="00000000-0000-0000-0000-000000000099",
        amount="100",
        occurred_at=datetime(2026, 7, 10, 0, 55, tzinfo=timezone.utc),
    )
    expression = {
        "version": 1,
        "root": {
            "op": "and",
            "window_seconds": 3600,
            "children": [
                {
                    "kind": "schedule",
                    "schedule": {
                        "kind": "cron",
                        "expression": "0 9 * * *",
                        "timezone": "Asia/Hong_Kong",
                    },
                },
                {
                    "kind": "event",
                    "event_type": "ledger.transaction.created",
                    "condition": {
                        "op": "compare",
                        "field": "category",
                        "operator": "eq",
                        "value": "Dining",
                    },
                    "coalesce_seconds": 0,
                },
            ],
        },
    }

    match = match_schedule_trigger_expression(
        expression,
        scheduled_at=datetime(2026, 7, 10, 1, 0, tzinfo=timezone.utc),
        history=[event],
    )

    assert match is not None
    assert match.event_ids == (str(event.id),)


@pytest.mark.parametrize("operator,value", [("eq", "91.00"), ("gte", 91), ("in", [91])])
def test_amount_comparison_uses_the_same_decimal_for_all_operators(operator, value):
    event = transaction_event(
        event_id="00000000-0000-0000-0000-000000000091",
        amount="91.0",
        occurred_at=datetime.now(timezone.utc),
    )
    condition = {
        "op": "compare",
        "field": "reporting_amount",
        "operator": operator,
        "value": value,
    }
    trigger = {"kind": "event", "event_type": event.event_type, "condition": condition}
    normalized = validate_trigger_expression({"version": 1, "root": trigger})
    assert match_event_trigger(normalized["root"], current=event, history=[event])


@pytest.mark.parametrize(
    "operator,value", [("gte", "HKD 598"), ("in", "91"), ("lte", "NaN")]
)
def test_invalid_amount_condition_cannot_be_saved_or_match_a_persisted_rule(
    operator, value
):
    event = transaction_event(
        event_id="00000000-0000-0000-0000-000000000091",
        amount="91",
        occurred_at=datetime.now(timezone.utc),
    )
    condition = {
        "op": "compare",
        "field": "reporting_amount",
        "operator": operator,
        "value": value,
    }
    trigger = {"kind": "event", "event_type": event.event_type, "condition": condition}
    with pytest.raises(InvalidTriggerError):
        validate_trigger_expression({"version": 1, "root": trigger})
    expression = {"version": 1, "root": trigger}
    assert trigger_history_requirements(expression).event_types == {event.event_type}
    assert str(value) in describe_trigger_expression(expression)
    assert match_event_trigger(trigger, current=event, history=[event]) is None


@pytest.mark.parametrize(
    "operator,value,matches",
    [
        ("contains", "Daily Expenses", True),
        ("contains", "Expenses", False),
        ("eq", "Daily Expenses", True),
        ("ne", ["Daily Expenses"], False),
    ],
)
def test_tag_picker_and_persisted_single_tag_comparisons(operator, value, matches):
    from dataclasses import replace

    event = transaction_event(
        event_id="00000000-0000-0000-0000-000000000091",
        amount="91",
        occurred_at=datetime.now(timezone.utc),
    )
    event = replace(event, payload={**event.payload, "tags": ["Daily Expenses"]})
    condition = {"op": "compare", "field": "tags", "operator": operator, "value": value}
    trigger = {"kind": "event", "event_type": event.event_type, "condition": condition}
    saved = validate_trigger_expression({"version": 1, "root": trigger})["root"]
    for candidate in (trigger, saved):
        assert (
            bool(match_event_trigger(candidate, current=event, history=[event]))
            is matches
        )
