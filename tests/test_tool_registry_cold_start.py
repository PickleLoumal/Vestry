from __future__ import annotations

import subprocess
import sys
from textwrap import dedent


def test_tool_definition_registry_initializes_explicit_runtime_owners() -> None:
    probe = dedent(
        """
        import sys

        from vestry.presentation.dependencies.providers import (
            get_tool_definition_registry,
        )

        registry = get_tool_definition_registry()
        assert registry.get("quant_deep_scan") is not None
        assert "vestry.agents.quant.agent" in sys.modules
        assert "vestry.market.engine" in sys.modules
        assert "openbb" in sys.modules
        assert "yfinance" in sys.modules
        assert "matplotlib" not in sys.modules
        """
    )

    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr or result.stdout


def test_quant_router_schema_import_does_not_initialize_market_runtime() -> None:
    probe = dedent(
        """
        import sys

        import vestry.presentation.routers.quant

        assert "matplotlib" not in sys.modules
        """
    )

    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr or result.stdout


def test_quant_agent_construction_uses_explicit_market_owner() -> None:
    probe = dedent(
        """
        import sys

        from vestry.agents.quant.agent import QuantAgent
        from vestry.market.engine import MarketDataEngine

        market_data = MarketDataEngine()
        agent = QuantAgent(market_data_provider=market_data)

        assert agent.market_data_provider is market_data
        assert "vestry.market.engine" in sys.modules
        assert "openbb" in sys.modules
        assert "matplotlib" not in sys.modules
        """
    )

    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr or result.stdout


def test_application_import_resolves_required_analysis_dependencies() -> None:
    probe = dedent(
        """
        import sys

        import vestry.presentation.app

        assert "vestry.agents.quant.agent" in sys.modules
        assert "vestry.market.engine" in sys.modules
        assert "openbb" in sys.modules
        assert "yfinance" in sys.modules
        assert "matplotlib" not in sys.modules
        """
    )

    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr or result.stdout
