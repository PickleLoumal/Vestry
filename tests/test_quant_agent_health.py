from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from vestry.agents.quant.agent import QuantAgent
from vestry.domain.health import DataHealthStatus
from vestry.orchestrator.models import QuantDirectives


@pytest.mark.asyncio
async def test_simulation_with_health_gracefully_falls_back_when_fx_lookup_fails(monkeypatch) -> None:
    agent = QuantAgent()
    monkeypatch.setattr(
        agent,
        "_resolve_reporting_fx_rate",
        AsyncMock(side_effect=ValueError("Missing FX rate for JPY/USD")),
    )

    report, health = await agent._simulation_with_health(
        QuantDirectives(
            analysis_mode="simulation",
            simulation_params={"amount": 100, "currency": "JPY"},
        )
    )

    assert health.status == DataHealthStatus.UNAVAILABLE
    assert report.simulation.expense_currency == "JPY"
    assert report.simulation.reporting_currency == "JPY"
    assert report.simulation.fx_rate_used == 1.0
