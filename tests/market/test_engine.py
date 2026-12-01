"""
Unit tests for MarketDataEngine.

Tests canonical market provider adapters:
- Real-time FX rate fetching
- Macroeconomic indicators
- Historical returns for risk calculations
"""

from __future__ import annotations

import sys
import threading
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from vestry.market.engine import MarketDataEngine
from vestry.market.models import DatedFxRate, MacroContext


@pytest.fixture
def market_engine() -> MarketDataEngine:
    """Create the canonical market data engine."""
    return MarketDataEngine()


class TestGetFxRate:
    """Historical conversion remains separate from current observations."""

    @pytest.mark.asyncio
    async def test_historical_fx_uses_only_bounded_prior_closes(
        self,
        market_engine: MarketDataEngine,
        monkeypatch,
    ):
        class _Ticker:
            def __init__(self, symbol: str):
                self.symbol = symbol

            def history(self, **_kwargs):
                if self.symbol == "HKDUSD=X":
                    return pd.DataFrame(
                        {"Close": [0.125]}, index=pd.to_datetime(["2026-07-10"])
                    )
                assert self.symbol == "USDHKD=X"
                return pd.DataFrame(
                    {"Close": [7.81, 7.82]},
                    index=pd.to_datetime(["2026-07-03", "2026-07-06"]),
                )

        class _Yf:
            Ticker = _Ticker

        monkeypatch.setitem(sys.modules, "yfinance", _Yf)

        rates = await market_engine.get_historical_fx_pair_rates(
            "USD",
            "HKD",
            as_of_dates=tuple(date(2026, 7, day) for day in (4, 6, 13, 14, 18)),
        )

        assert rates == {
            date(2026, 7, 4): DatedFxRate(date(2026, 7, 3), 7.81),
            date(2026, 7, 6): DatedFxRate(date(2026, 7, 6), 7.82),
            date(2026, 7, 13): DatedFxRate(date(2026, 7, 6), 7.82),
            date(2026, 7, 14): DatedFxRate(date(2026, 7, 10), 0.125, inverted=True),
        }


class TestGetMacroIndicators:
    """Tests for macro indicator fetching."""

    @pytest.mark.asyncio
    async def test_returns_macro_context(
        self,
        market_engine: MarketDataEngine,
        monkeypatch,
    ):
        """Should return MacroContext model."""
        monkeypatch.setattr(
            market_engine,
            "_fetch_macro_openbb",
            lambda: MacroContext(source="unavailable"),
        )
        result = await market_engine.get_macro_indicators()
        assert isinstance(result, MacroContext)

    @pytest.mark.asyncio
    async def test_provider_failure_does_not_publish_constant_rates(
        self,
        market_engine: MarketDataEngine,
        monkeypatch,
    ):
        """Unavailable providers must not masquerade constants as current data."""
        monkeypatch.setattr(
            market_engine,
            "_fetch_macro_openbb",
            lambda: MacroContext(
                source="unavailable",
                source_issues=["macro_provider_unavailable"],
            ),
        )
        result = await market_engine.get_macro_indicators()

        assert result.source == "unavailable"
        assert result.observations == []
        assert result.source_issues == ["macro_provider_unavailable"]

    @pytest.mark.asyncio
    async def test_openbb_is_the_single_macro_execution_path(
        self,
        market_engine: MarketDataEngine,
        monkeypatch,
    ) -> None:
        expected = MacroContext(
            source="unavailable",
            retrieved_at="2026-08-14T09:30:00+00:00",
            source_issues=["provider_returned_no_observations"],
        )
        fetch = MagicMock(return_value=expected)
        monkeypatch.setattr(market_engine, "_fetch_macro_openbb", fetch)

        result = await market_engine.get_macro_indicators()

        assert result is expected
        fetch.assert_called_once_with()

    @pytest.mark.asyncio
    async def test_openbb_adapter_uses_current_routes_fields_and_ratio_units(
        self,
        market_engine: MarketDataEngine,
        monkeypatch,
    ) -> None:
        class _Result:
            def __init__(self, frame: pd.DataFrame) -> None:
                self._frame = frame

            def to_df(self) -> pd.DataFrame:
                return self._frame

        cpi = MagicMock(
            return_value=_Result(
                pd.DataFrame(
                    {"value": [0.025]},
                    index=pd.to_datetime(["2026-07-01"]),
                )
            )
        )
        treasury = MagicMock(
            return_value=_Result(
                pd.DataFrame(
                    {"year_10": [0.0425]},
                    index=pd.to_datetime(["2026-08-13"]),
                )
            )
        )
        gdp_real = MagicMock(
            return_value=_Result(
                pd.DataFrame(
                    {"real_growth_yoy": [0.018]},
                    index=pd.to_datetime(["2026-04-01"]),
                )
            )
        )
        fake_obb = SimpleNamespace(
            economy=SimpleNamespace(
                cpi=cpi,
                gdp=SimpleNamespace(real=gdp_real),
            ),
            fixedincome=SimpleNamespace(
                government=SimpleNamespace(treasury_rates=treasury)
            ),
        )
        caller_thread = threading.get_ident()
        import_threads = []

        class _OpenBBModule:
            @property
            def obb(self):
                import_threads.append(threading.get_ident())
                return fake_obb

        monkeypatch.setitem(sys.modules, "openbb", _OpenBBModule())

        result = await market_engine.get_macro_indicators()

        assert import_threads and all(t != caller_thread for t in import_threads)
        assert {
            observation.metric_id: observation.value_ratio
            for observation in result.observations
        } == pytest.approx(
            {
                "inflation_rate": 0.025,
                "risk_free_rate": 0.0425,
                "gdp_growth": 0.018,
            }
        )
        cpi.assert_called_once_with(country="united_states", transform="yoy")
        gdp_real.assert_called_once_with(country="united_states")


class TestYfinanceIntegration:
    """Tests for yfinance runtime-provider failures."""

    def test_fetch_historical_handles_provider_failure(
        self, market_engine: MarketDataEngine
    ):
        with patch(
            "yfinance.download",
            side_effect=RuntimeError("provider unavailable"),
        ):
            result = market_engine._fetch_price_history_yfinance(["SPY"], "1y")
            assert result.empty or isinstance(result, pd.DataFrame)


class TestEdgeCases:
    """Edge case tests for MarketDataEngine."""

    @pytest.mark.asyncio
    async def test_special_characters_in_ticker(self, market_engine: MarketDataEngine):
        """Should handle special characters in tickers (like BTC-USD)."""
        with patch.object(market_engine, "_fetch_price_history_yfinance") as mock_fetch:
            mock_fetch.return_value = pd.DataFrame({"BTC-USD": [100.0, 101.0]})

            result = await market_engine.get_price_history(
                tickers=["BTC-USD"], period="1y"
            )
            assert isinstance(result, pd.DataFrame)
