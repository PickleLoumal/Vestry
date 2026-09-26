"""Focused validation tests for canonical market-data models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.market.models import (
    MacroContext,
    MacroObservation,
)


def test_macro_context_requires_observations_for_openbb() -> None:
    with pytest.raises(ValidationError, match="requires at least one"):
        MacroContext(source="openbb")


def test_macro_context_rejects_duplicate_metric_identity() -> None:
    observation = MacroObservation(
        metric_id="inflation_rate",
        value_ratio=0.02,
        entity_id="US",
        observation_date="2026-08-01",
        source_key="cpi",
    )

    with pytest.raises(ValidationError, match="unique metric ids"):
        MacroContext(
            source="openbb",
            observations=[observation, observation],
        )
