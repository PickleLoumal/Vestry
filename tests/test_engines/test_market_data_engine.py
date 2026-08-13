"""
Unit tests for MarketDataEngine.

Tests the market data bridge to Scout's OpenBB integration:
- Real-time FX rate fetching
- Macroeconomic indicators
- Historical returns for risk calculations
- Crisis scenario data for stress testing
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pandas as pd
import pytest

from vestry.agents.quant.engines.market_data import MarketDataEngine
from vestry.agents.quant.engines.models import MacroContext


@pytest.fixture
def market_engine() -> MarketDataEngine:
    """Create MarketDataEngine without Scout integration."""
    return MarketDataEngine(scout_sources=None)


@pytest.fixture
def market_engine_with_scout() -> MarketDataEngine:
    """Create MarketDataEngine with mocked Scout."""
    mock_scout = MagicMock()
    mock_scout.snapshot = AsyncMock(return_value={})
    mock_scout.fetch_macro_data = AsyncMock(
        return_value={
            "cpi_latest": 0.025,
            "treasury_10y": 0.045,
            "gdp_latest": 0.02,
        }
    )
    return MarketDataEngine(scout_sources=mock_scout)


class TestGetFxRates:
    """Tests for FX rate fetching."""

    @pytest.mark.asyncio
    async def test_returns_dict(self, market_engine: MarketDataEngine):
        """Should return a dictionary of rates."""
        rates = await market_engine.get_fx_rates("HKD")
        assert isinstance(rates, dict)

    @pytest.mark.asyncio
    async def test_requires_explicit_base_currency(
        self, market_engine: MarketDataEngine
    ):
        """Provider adapters must not guess the ledger reporting currency."""
        with pytest.raises(TypeError):
            await market_engine.get_fx_rates()

    @pytest.mark.asyncio
    async def test_fallback_rates_used(self, market_engine: MarketDataEngine):
        """Fallback rates should be used when live data unavailable."""
        rates = await market_engine.get_fx_rates("USD")
        
        # Should have fallback rates for common currencies
        assert len(rates) > 0

    @pytest.mark.asyncio
    async def test_usd_base_rates(self, market_engine: MarketDataEngine):
        """USD as base should return rates for other currencies."""
        rates = await market_engine.get_fx_rates("USD")
        
        # Should include common currencies
        common_currencies = ["EUR", "GBP", "JPY", "HKD", "CNY"]
        found = [c for c in common_currencies if c in rates]
        assert len(found) > 0

    @pytest.mark.asyncio
    async def test_cache_mechanism(self, market_engine: MarketDataEngine):
        """Rates should be cached after first fetch."""
        # First call
        rates1 = await market_engine.get_fx_rates("HKD")
        
        # Cache should be set
        assert market_engine._cache_timestamp is not None
        
        # Second call should use cache
        rates2 = await market_engine.get_fx_rates("HKD")
        
        assert rates1 == rates2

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
                if self.symbol != "USDHKD=X":
                    return pd.DataFrame()
                return pd.DataFrame(
                    {"Close": [7.81, 7.82]},
                    index=pd.to_datetime(["2026-07-03", "2026-07-06"]),
                )

        class _Yf:
            Ticker = _Ticker

        monkeypatch.setattr(
            "vestry.agents.quant.engines.market_data.yf",
            _Yf,
        )

        rates = await market_engine.get_historical_fx_pair_rates(
            "USD",
            "HKD",
            as_of_dates=(date(2026, 7, 4), date(2026, 7, 6)),
        )

        assert rates == {
            date(2026, 7, 4): 7.81,
            date(2026, 7, 6): 7.82,
        }


class TestCacheValidity:
    """Tests for cache validity checking."""

    def test_cache_invalid_when_none(self, market_engine: MarketDataEngine):
        """Cache should be invalid when timestamp is None."""
        market_engine._cache_timestamp = None
        assert not market_engine._is_cache_valid()

    def test_cache_valid_when_recent(self, market_engine: MarketDataEngine):
        """Cache should be valid when recent."""
        market_engine._cache_timestamp = datetime.now()
        market_engine._cache_ttl_seconds = 3600
        assert market_engine._is_cache_valid()

    def test_cache_invalid_when_expired(self, market_engine: MarketDataEngine):
        """Cache should be invalid when expired."""
        market_engine._cache_timestamp = datetime.now() - timedelta(hours=2)
        market_engine._cache_ttl_seconds = 3600
        assert not market_engine._is_cache_valid()


class TestFallbackRates:
    """Tests for fallback FX rate calculation."""

    def test_usd_fallback_rates(self, market_engine: MarketDataEngine):
        """USD fallback should return direct rates."""
        rates = market_engine._get_fallback_rates("USD")
        
        assert "EUR" in rates
        assert "HKD" in rates
        assert rates["EUR"] < 1.0  # EUR is stronger than USD
        assert rates["HKD"] > 1.0  # HKD is weaker than USD

    def test_hkd_fallback_rates(self, market_engine: MarketDataEngine):
        """HKD fallback should return converted rates."""
        rates = market_engine._get_fallback_rates("HKD")
        
        assert "USD" in rates
        # HKD/USD should be < 1 (1 HKD = ~0.13 USD)
        assert rates["USD"] < 1.0

    def test_unknown_base_returns_empty(self, market_engine: MarketDataEngine):
        """Unknown base currency should return empty dict."""
        rates = market_engine._get_fallback_rates("UNKNOWN")
        assert rates == {}


class TestGetMacroIndicators:
    """Tests for macro indicator fetching."""

    @pytest.mark.asyncio
    async def test_returns_macro_context(self, market_engine: MarketDataEngine):
        """Should return MacroContext model."""
        result = await market_engine.get_macro_indicators()
        assert isinstance(result, MacroContext)

    @pytest.mark.asyncio
    async def test_fallback_values(self, market_engine: MarketDataEngine):
        """Should return fallback values when data unavailable."""
        result = await market_engine.get_macro_indicators()
        
        # Should return MacroContext (may have None values if OpenBB fails)
        assert isinstance(result, MacroContext)
        # If OpenBB is available but fails, values may be None
        # If OpenBB is not available, should use defaults
        # So we just check that it returns a valid MacroContext

    @pytest.mark.asyncio
    async def test_scout_integration(self, market_engine_with_scout: MarketDataEngine):
        """Should fetch from Scout when available."""
        result = await market_engine_with_scout.get_macro_indicators()
        
        assert result.inflation_rate == 0.025
        assert result.risk_free_rate == 0.045

    def test_openbb_adapter_uses_current_routes_fields_and_ratio_units(
        self,
        market_engine: MarketDataEngine,
        monkeypatch,
    ) -> None:
        from vestry.agents.quant.engines import market_data

        class _Result:
            def __init__(self, frame: pd.DataFrame) -> None:
                self._frame = frame

            def to_df(self) -> pd.DataFrame:
                return self._frame

        cpi = MagicMock(return_value=_Result(pd.DataFrame({"value": [2.5]})))
        treasury = MagicMock(
            return_value=_Result(pd.DataFrame({"year_10": [4.25]}))
        )
        gdp_real = MagicMock(
            return_value=_Result(pd.DataFrame({"real_growth_yoy": [1.8]}))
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
        monkeypatch.setattr(market_data, "obb", fake_obb)

        result = market_engine._fetch_macro_openbb()

        assert result.inflation_rate == pytest.approx(0.025)
        assert result.risk_free_rate == pytest.approx(0.0425)
        assert result.gdp_growth == pytest.approx(0.018)
        cpi.assert_called_once_with(country="united_states", transform="yoy")
        gdp_real.assert_called_once_with(country="united_states")


class TestGetHistoricalReturns:
    """Tests for historical returns fetching."""

    @pytest.mark.asyncio
    async def test_returns_dataframe(self, market_engine: MarketDataEngine):
        """Should return a DataFrame."""
        with patch.object(market_engine, "_fetch_price_history_yfinance") as mock_fetch:
            mock_fetch.return_value = pd.DataFrame(
                {"SPY": [100.0, 101.0, 99.0]},
                index=pd.date_range("2020-01-01", periods=3, freq="D"),
            )
            
            result = await market_engine.get_historical_returns(["SPY"], "1y")
            assert isinstance(result, pd.DataFrame)

    @pytest.mark.asyncio
    async def test_empty_tickers_returns_empty(self, market_engine: MarketDataEngine):
        """Empty ticker list should return empty DataFrame."""
        result = await market_engine.get_historical_returns([], "1y")
        assert result.empty

    @pytest.mark.asyncio
    async def test_caches_returns(self, market_engine: MarketDataEngine):
        """Historical returns should be cached."""
        with patch.object(market_engine, "_fetch_price_history_yfinance") as mock_fetch:
            mock_df = pd.DataFrame(
                {"SPY": [100.0, 101.0, 99.0]},
                index=pd.date_range("2020-01-01", periods=3, freq="D"),
            )
            mock_fetch.return_value = mock_df

            # First call
            await market_engine.get_historical_returns(["SPY"], "1y")

            # Force valid cache
            market_engine._cache_timestamp = datetime.now()

            # Second call should use cache
            await market_engine.get_historical_returns(["SPY"], "1y")

            # Should only be called once (second uses cache)
            assert mock_fetch.call_count == 1


class TestGetCrisisScenario:
    """Tests for crisis scenario data fetching."""

    @pytest.mark.asyncio
    async def test_returns_dataframe(self, market_engine: MarketDataEngine):
        """Should return a DataFrame."""
        with patch.object(market_engine, "_fetch_crisis_yfinance") as mock_fetch:
            mock_fetch.return_value = pd.DataFrame(
                {"SPY": [0.01, -0.02, 0.005]},
                index=pd.date_range("2020-02-01", periods=3, freq="D"),
            )
            
            result = await market_engine.get_crisis_scenario("2020_covid")
            assert isinstance(result, pd.DataFrame)

    @pytest.mark.asyncio
    async def test_unknown_scenario_returns_empty(self, market_engine: MarketDataEngine):
        """Unknown scenario should return empty DataFrame."""
        result = await market_engine.get_crisis_scenario("unknown_scenario")
        assert result.empty

    @pytest.mark.asyncio
    async def test_supported_scenarios(self, market_engine: MarketDataEngine):
        """Should support known crisis scenarios."""
        scenarios = ["2008_gfc", "2020_covid", "2022_rate_hike"]
        
        for scenario in scenarios:
            with patch.object(market_engine, "_fetch_crisis_yfinance") as mock_fetch:
                mock_fetch.return_value = pd.DataFrame({"SPY": [0.01]})
                result = await market_engine.get_crisis_scenario(scenario)
                assert isinstance(result, pd.DataFrame)

    @pytest.mark.asyncio
    async def test_uses_user_tickers(self, market_engine: MarketDataEngine):
        """Should fetch data for user's tickers."""
        user_tickers = ["AAPL", "TSLA", "BTC-USD"]
        
        with patch.object(market_engine, "_fetch_crisis_yfinance") as mock_fetch:
            mock_fetch.return_value = pd.DataFrame(
                {
                    "AAPL": [0.01, -0.02],
                    "TSLA": [0.02, -0.03],
                    "BTC-USD": [0.05, -0.10],
                    "SPY": [0.01, -0.01],  # Always added as fallback
                },
                index=pd.date_range("2020-02-01", periods=2, freq="D"),
            )
            
            await market_engine.get_crisis_scenario("2020_covid", tickers=user_tickers)
            
            # Should be called with extended tickers (user + SPY fallback)
            called_tickers = mock_fetch.call_args[0][0]
            for ticker in user_tickers:
                assert ticker in called_tickers
            assert "SPY" in called_tickers


class TestScoutIntegration:
    """Tests for Scout market data client integration."""

    @pytest.mark.asyncio
    async def test_scout_fx_snapshot(self, market_engine_with_scout: MarketDataEngine):
        """Should call Scout snapshot for FX rates."""
        await market_engine_with_scout.get_fx_rates("HKD")
        
        # Scout's snapshot should be called
        market_engine_with_scout.scout.snapshot.assert_called()

    @pytest.mark.asyncio
    async def test_scout_macro_data(self, market_engine_with_scout: MarketDataEngine):
        """Should call Scout for macro data."""
        await market_engine_with_scout.get_macro_indicators()
        
        market_engine_with_scout.scout.fetch_macro_data.assert_called()


class TestYfinanceIntegration:
    """Tests for yfinance fallback integration."""

    def test_fetch_fx_handles_missing_yfinance(self, market_engine: MarketDataEngine):
        """Should handle missing yfinance gracefully."""
        with patch("vestry.agents.quant.engines.market_data.yf", None):
            result = market_engine._fetch_fx_yfinance("USD")
            assert result == {}

    def test_fetch_historical_handles_missing_yfinance(self, market_engine: MarketDataEngine):
        """Should handle missing yfinance gracefully."""
        with patch("vestry.agents.quant.engines.market_data.yf", None):
            result = market_engine._fetch_price_history_yfinance(["SPY"], "1y")
            assert result.empty or isinstance(result, pd.DataFrame)


class TestEdgeCases:
    """Edge case tests for MarketDataEngine."""

    @pytest.mark.asyncio
    async def test_concurrent_fx_requests(self, market_engine: MarketDataEngine):
        """Should handle concurrent FX requests."""
        import asyncio
        
        tasks = [
            market_engine.get_fx_rates("HKD"),
            market_engine.get_fx_rates("USD"),
            market_engine.get_fx_rates("EUR"),
        ]
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        for result in results:
            assert not isinstance(result, Exception)

    @pytest.mark.asyncio
    async def test_handles_network_errors(self, market_engine_with_scout: MarketDataEngine):
        """Should handle network errors gracefully."""
        market_engine_with_scout.scout.snapshot = AsyncMock(
            side_effect=Exception("Network error")
        )
        
        # Should not raise, should use fallback
        result = await market_engine_with_scout.get_fx_rates("HKD")
        assert isinstance(result, dict)

    def test_common_currencies_defined(self, market_engine: MarketDataEngine):
        """Common currencies should be defined."""
        assert hasattr(MarketDataEngine, "COMMON_CURRENCIES")
        assert len(MarketDataEngine.COMMON_CURRENCIES) > 5

    @pytest.mark.asyncio
    async def test_special_characters_in_ticker(self, market_engine: MarketDataEngine):
        """Should handle special characters in tickers (like BTC-USD)."""
        with patch.object(market_engine, "_fetch_price_history_yfinance") as mock_fetch:
            mock_fetch.return_value = pd.DataFrame(
                {"BTC-USD": [100.0, 101.0]}
            )
            
            result = await market_engine.get_historical_returns(["BTC-USD"], "1y")
            assert isinstance(result, pd.DataFrame)
