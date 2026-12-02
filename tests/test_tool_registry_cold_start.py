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
        assert registry.get("analysis_exec") is not None
        assert registry.get("vql_propose") is not None
        assert "vestry.market.engine" in sys.modules
        assert "openbb" not in sys.modules
        assert "yfinance" not in sys.modules
        assert "pandas" not in sys.modules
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


def test_financial_router_schema_import_does_not_initialize_market_runtime() -> None:
    probe = dedent(
        """
        import sys

        import vestry.presentation.routers.financial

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


def test_financial_catalog_construction_uses_explicit_market_owner() -> None:
    probe = dedent(
        """
        import sys

        from vestry.application.services.vql_financial import financial_relations
        from vestry.data_contract import columns_for_model
        from vestry.market.engine import MarketDataEngine

        market_data = MarketDataEngine()
        relations = financial_relations(market_data, columns_for_model)

        assert any(r.view == "health" for r in relations)
        assert "vestry.market.engine" in sys.modules
        assert "openbb" not in sys.modules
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

        assert "vestry.runtime.loop.execution" not in sys.modules
        assert "vestry.market.engine" in sys.modules
        assert "openbb" not in sys.modules
        assert "yfinance" not in sys.modules
        assert "pandas" not in sys.modules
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


def test_empty_price_history_loads_pandas_off_the_event_loop() -> None:
    probe = dedent(
        """
        import asyncio
        import builtins
        import sys
        import threading
        from vestry.market.engine import MarketDataEngine

        assert "pandas" not in sys.modules
        main_thread = threading.get_ident()
        original_import = builtins.__import__
        first_import_threads = []
        def importing(name, *args, **kwargs):
            if name == "pandas" and name not in sys.modules:
                first_import_threads.append(threading.get_ident())
            return original_import(name, *args, **kwargs)
        builtins.__import__ = importing
        async def check():
            engine = MarketDataEngine()
            frame = await engine.get_price_history(tickers=[], period="3mo")
            import pandas as pd
            assert isinstance(frame, pd.DataFrame)
            assert frame.empty
            assert first_import_threads
            assert all(thread != main_thread for thread in first_import_threads)
            result = await engine.get_quote_history(tickers=[], period="3mo")
            assert result["availability"] == "unavailable"
            assert result["source_issues"] == ["quote_provider_unavailable"]
        asyncio.run(check())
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
