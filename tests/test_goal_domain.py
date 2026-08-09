from decimal import Decimal

import pytest

from vestry.domain.goals import (
    GOAL_FACTOR_CATALOG,
    aggregate_goal_health,
    assess_factor,
    canonical_goal_factor_window,
    validate_factor_rule,
)


def test_factor_registry_is_closed_and_direction_is_fixed() -> None:
    with pytest.raises(ValueError, match="Unknown Goal factor"):
        validate_factor_rule(
            {
                "metric_key": "invented_metric",
                "scope": {"type": "ledger"},
                "window": {"kind": "current_position"},
                "direction": "at_least",
                "healthy_boundary": 10,
                "critical_boundary": 5,
            }
        )

    assert GOAL_FACTOR_CATALOG["monthly_expense"].direction == "at_most"


def test_factor_registry_rejects_unimplemented_scope_and_window() -> None:
    rule = {
        "metric_key": "liquid_assets",
        "scope": {"type": "account", "id": "account-1"},
        "window": {"kind": "current_position"},
        "direction": "at_least",
        "healthy_boundary": 100,
        "critical_boundary": 50,
    }
    with pytest.raises(ValueError, match="liquid_assets supports scopes: ledger"):
        validate_factor_rule(rule)

    rule["scope"] = {"type": "ledger"}
    rule["window"] = {"kind": "calendar_month"}
    with pytest.raises(ValueError, match="does not support window"):
        validate_factor_rule(rule)


def test_non_trailing_window_drops_transport_null_months() -> None:
    assert canonical_goal_factor_window({"kind": "calendar_month", "months": None}) == {
        "kind": "calendar_month"
    }


@pytest.mark.parametrize(
    ("value", "expected_health", "expected_gap"),
    [
        (Decimal("7"), "healthy", Decimal("1")),
        (Decimal("6"), "healthy", Decimal("0")),
        (Decimal("5.2"), "at_risk", Decimal("-0.8")),
        (Decimal("4"), "critical", Decimal("-2")),
        (Decimal("3"), "critical", Decimal("-3")),
    ],
)
def test_at_least_health_uses_signed_gap_to_healthy_boundary(
    value: Decimal,
    expected_health: str,
    expected_gap: Decimal,
) -> None:
    assert assess_factor(
        value=value,
        direction="at_least",
        healthy_boundary=Decimal("6"),
        critical_boundary=Decimal("4"),
    ) == (expected_health, expected_gap)


@pytest.mark.parametrize(
    ("value", "expected_health", "expected_gap"),
    [
        (Decimal("80"), "healthy", Decimal("20")),
        (Decimal("100"), "healthy", Decimal("0")),
        (Decimal("120"), "at_risk", Decimal("-20")),
        (Decimal("150"), "critical", Decimal("-50")),
    ],
)
def test_at_most_health_uses_signed_gap_to_healthy_boundary(
    value: Decimal,
    expected_health: str,
    expected_gap: Decimal,
) -> None:
    assert assess_factor(
        value=value,
        direction="at_most",
        healthy_boundary=Decimal("100"),
        critical_boundary=Decimal("150"),
    ) == (expected_health, expected_gap)


def test_goal_health_is_weakest_required_factor_without_averaging() -> None:
    assert aggregate_goal_health(
        [
            ("healthy", "required"),
            ("critical", "required"),
            ("healthy", "informational"),
        ]
    ) == ("critical", "complete", 1)


def test_unavailable_required_factor_makes_health_unknown() -> None:
    health, completeness, weakest = aggregate_goal_health(
        [("healthy", "required"), ("unknown", "required")]
    )
    assert (health, completeness, weakest) == ("unknown", "partial", 1)


def test_funding_only_goal_has_no_factor_health() -> None:
    assert aggregate_goal_health([]) == ("unknown", "none", None)
