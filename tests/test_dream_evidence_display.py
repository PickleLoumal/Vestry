"""Dream evidence display_value must be human-scale, not float residue."""

from __future__ import annotations

from decimal import Decimal

from vestry.agents.dream.evidence import extract_dream_snapshot_evidence
from vestry.attribution.tool_evidence import (
    observation_to_evidence,
    observations_to_evidence,
)


def _section(value: dict) -> dict:
    return {
        "availability": "available",
        "as_of": "2026-07-31",
        "observed_at": "2026-07-31T12:00:00+00:00",
        "value": value,
    }


def _by_locator(observations: list, needle: str):
    return next(obs for obs in observations if needle in obs.locator)


def test_dream_snapshot_evidence_formats_currency_percent_and_months() -> None:
    observations = extract_dream_snapshot_evidence(
        {
            "snapshot_id": "snap-test",
            "context": {
                "as_of": "2026-07-31",
                "observed_at": "2026-07-31T12:00:00+00:00",
                "sections": {
                    "net_worth": _section(
                        {
                            "currency": "HKD",
                            "net_worth": "101887.19780025302",
                            "liquid_assets": "95000.1",
                            "total_assets": "120000",
                            "total_liabilities": "18112.80219974698",
                        }
                    ),
                    "budget": _section(
                        {
                            "currency": "HKD",
                            "categories": [
                                {
                                    "name": "Food",
                                    "planned_amount": "5000",
                                    "spent_amount": "3248.123456",
                                    "remaining_amount": "1751.876544",
                                    "allocation_pct": "64.961234567",
                                }
                            ],
                        }
                    ),
                    "liquidity_coverage": _section(
                        {
                            "currency": "HKD",
                            "months": "3.2707839214806116",
                            "liquid_assets": "95000.1",
                            "average_expense": "29045.55",
                        }
                    ),
                    "cash_flow_window": _section(
                        {
                            "currency": "HKD",
                            "months": 3,
                            "average_income": "40000",
                            "average_expense": "29045.55",
                            "average_net": "10954.45",
                        }
                    ),
                },
            },
        }
    )

    net_worth = _by_locator(observations, "sections.net_worth.value.net_worth")
    assert net_worth.display_value == "101,887.20 HKD"
    assert net_worth.numeric_value == Decimal("101887.19780025302")

    allocation = _by_locator(observations, "allocation_pct")
    assert allocation.display_value == "64.96%"

    coverage_months = _by_locator(
        observations, "sections.liquidity_coverage.value.months"
    )
    assert coverage_months.display_value == "3.27"
    assert coverage_months.unit == "month"
    coverage_draft = observation_to_evidence(
        coverage_months,
        source_revision="dream-test-v1",
    )
    assert coverage_draft.quantity is not None
    assert coverage_draft.quantity.dimension == "duration"
    assert coverage_draft.quantity.canonical_unit == "month"

    window_months = _by_locator(observations, "sections.cash_flow_window.value.months")
    assert window_months.display_value == "3"

    spent = _by_locator(observations, "spent_amount")
    assert spent.display_value == "3,248.12 HKD"


def test_dream_display_uses_currency_half_up_and_duration_half_even() -> None:
    observations = extract_dream_snapshot_evidence(
        {
            "snapshot_id": "snap-rounding",
            "context": {
                "sections": {
                    "net_worth": _section(
                        {
                            "currency": "HKD",
                            "net_worth": Decimal("1.005"),
                        }
                    ),
                    "liquidity_coverage": _section(
                        {
                            "months": Decimal("1.005"),
                        }
                    ),
                }
            },
        }
    )

    net_worth = _by_locator(observations, "sections.net_worth.value.net_worth")
    assert net_worth.display_value == "1.01 HKD"
    draft = observation_to_evidence(
        net_worth,
        source_revision="dream-rounding-v1",
    )
    assert draft.quantity is not None
    assert draft.quantity.decimal_value == Decimal("1.005")
    assert len(draft.presentations) == 1
    assert draft.presentations[0].display_decimal == Decimal("1.01")
    assert draft.presentations[0].rounding_mode == "ROUND_HALF_UP"

    drafts = observations_to_evidence(
        observations,
        source_revision="dream-rounding-v1",
    )
    months = next(
        item
        for item in drafts
        if "sections.liquidity_coverage.value.months" in item.locator
    )
    assert months.display_value == "1"
    assert months.quantity is not None
    assert months.quantity.canonical_unit == "month"


def test_large_finite_decimal_does_not_abort_dream_evidence_extraction() -> None:
    large_value = Decimal("1E+1000")
    observations = extract_dream_snapshot_evidence(
        {
            "snapshot_id": "snap-large-decimal",
            "context": {
                "sections": {
                    "net_worth": _section(
                        {
                            "currency": "HKD",
                            "net_worth": large_value,
                            "liquid_assets": Decimal("2.005"),
                        }
                    )
                }
            },
        }
    )

    large = _by_locator(observations, "sections.net_worth.value.net_worth")
    following = _by_locator(observations, "sections.net_worth.value.liquid_assets")
    assert large.numeric_value == large_value
    assert large.display_value.endswith(".00 HKD")
    assert (
        Decimal(large.display_value.removesuffix(" HKD").replace(",", ""))
        == large_value
    )
    assert following.display_value == "2.01 HKD"

    drafts = observations_to_evidence(
        observations,
        source_revision="dream-large-decimal-v1",
    )
    large_draft = next(item for item in drafts if item.locator == large.locator)
    assert large_draft.quantity is not None
    assert large_draft.quantity.decimal_value == large_value


def test_dream_evidence_extraction_never_silently_drops_late_sections() -> None:
    observations = extract_dream_snapshot_evidence(
        {
            "snapshot_id": "snap-complete-evidence",
            "context": {
                "sections": {
                    "budget_plan": _section(
                        {
                            "categories": [
                                {"name": f"Category {index}", "amount": index}
                                for index in range(140)
                            ]
                        }
                    ),
                    "goals": _section(
                        {
                            "items": [
                                {
                                    "id": "goal-final",
                                    "name": "Final goal",
                                    "current_amount": "25000.00",
                                }
                            ]
                        }
                    ),
                }
            },
        }
    )

    assert len(observations) > 120
    assert any(
        observation.locator == "context.sections.goals.value.items.0.current_amount"
        for observation in observations
    )
