from datetime import datetime, timezone

import pytest

from vestry.automation.triggers import (
    InvalidTriggerError,
    compile_trigger_description,
    compute_next_schedule_match,
    describe_trigger_expression,
    validate_trigger_expression,
)


def test_nested_trigger_expression_requires_a_window_for_cross_trigger_and() -> None:
    expression = {
        "version": 1,
        "root": {
            "op": "and",
            "children": [
                {
                    "kind": "schedule",
                    "schedule": {
                        "kind": "cron",
                        "expression": "0 3 * * *",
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
                    "coalesce_seconds": 300,
                },
            ],
        },
    }

    with pytest.raises(InvalidTriggerError, match="window_seconds"):
        validate_trigger_expression(expression)

    expression["root"]["window_seconds"] = 604800
    validated = validate_trigger_expression(expression)

    assert validated == expression
    assert compute_next_schedule_match(
        validated,
        after=datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc),
    ) == datetime(2026, 7, 10, 19, 0, tzinfo=timezone.utc)


def test_event_aggregate_supports_count_and_reporting_amount_sum() -> None:
    expression = {
        "version": 1,
        "root": {
            "kind": "event",
            "event_type": "ledger.transaction.created",
            "condition": {
                "op": "and",
                "children": [
                    {
                        "op": "aggregate",
                        "function": "count",
                        "window_seconds": 604800,
                        "operator": "gte",
                        "value": 3,
                    },
                    {
                        "op": "aggregate",
                        "function": "sum",
                        "field": "amount",
                        "window_seconds": 604800,
                        "operator": "gt",
                        "value": 1000,
                    },
                ],
            },
            "coalesce_seconds": 300,
        },
    }

    validated = validate_trigger_expression(expression)
    assert validated["root"]["condition"]["children"][1]["field"] == (
        "reporting_amount"
    )


def test_trigger_compiler_builds_transaction_event_and_human_preview() -> None:
    expression = compile_trigger_description(
        "当出现 Apple transaction 之后运行",
        timezone="Asia/Hong_Kong",
    )

    assert expression["root"]["kind"] == "event"
    assert expression["root"]["event_type"] == "ledger.transaction.created"
    assert expression["root"]["condition"] == {
        "op": "compare",
        "field": "description",
        "operator": "contains",
        "value": "Apple",
    }
    assert "Apple" in describe_trigger_expression(expression)
