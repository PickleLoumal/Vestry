from datetime import datetime, timezone

import pytest

from vestry.automation.triggers import (
    MAX_TRIGGER_WINDOW_SECONDS,
    InvalidTriggerError,
    compile_trigger_description,
    compute_next_schedule_match,
    describe_trigger_expression,
    trigger_history_requirements,
    validate_trigger_expression,
)


@pytest.mark.parametrize("window_seconds", [True, MAX_TRIGGER_WINDOW_SECONDS + 1])
def test_aggregate_window_rejects_unsafe_integer_values(
    window_seconds: object,
) -> None:
    expression = {
        "version": 1,
        "root": {
            "kind": "event",
            "event_type": "ledger.transaction.created",
            "condition": {
                "op": "aggregate",
                "function": "count",
                "window_seconds": window_seconds,
                "operator": "gte",
                "value": 1,
            },
        },
    }

    with pytest.raises(InvalidTriggerError, match="window_seconds must be between"):
        validate_trigger_expression(expression)


def test_event_coalesce_rejects_boolean_value() -> None:
    expression = {
        "version": 1,
        "root": {
            "kind": "event",
            "event_type": "ledger.transaction.created",
            "condition": {
                "op": "compare",
                "field": "description",
                "operator": "ne",
                "value": "",
            },
            "coalesce_seconds": False,
        },
    }

    with pytest.raises(InvalidTriggerError, match="coalesce_seconds"):
        validate_trigger_expression(expression)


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


def test_trigger_history_requirements_skip_history_for_current_event_compare() -> None:
    expression = compile_trigger_description(
        "当出现 Apple transaction 之后运行",
        timezone="Asia/Hong_Kong",
    )

    requirements = trigger_history_requirements(expression)

    assert requirements.event_types == frozenset({"ledger.transaction.created"})
    assert requirements.lookback_seconds == 0
    assert requirements.requires_history is False


def test_trigger_history_requirements_use_largest_group_or_aggregate_window() -> None:
    expression = validate_trigger_expression(
        {
            "version": 1,
            "root": {
                "op": "and",
                "window_seconds": 604800,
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
                            "op": "aggregate",
                            "function": "count",
                            "window_seconds": 86400,
                            "operator": "gte",
                            "value": 3,
                        },
                    },
                ],
            },
        }
    )

    requirements = trigger_history_requirements(expression)

    assert requirements.event_types == frozenset({"ledger.transaction.created"})
    assert requirements.lookback_seconds == 604800
    assert requirements.requires_history is True


def test_week_interval_summary_names_selected_weekday_and_time() -> None:
    expression = {
        "version": 1,
        "root": {
            "kind": "schedule",
            "schedule": {
                "kind": "interval",
                "every": 1,
                "unit": "week",
                "days_of_week": [6],
                "local_time": "09:00",
                "anchor_date": "2026-07-31",
                "timezone": "Asia/Hong_Kong",
            },
        },
    }

    assert describe_trigger_expression(expression) == (
        "Saturdays at 9:00 AM (Asia/Hong_Kong)"
    )
