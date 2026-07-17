"""
Market Data Engine: Bridge to Scout's OpenBB integration.

Replaces hardcoded DEFAULT_RATES with real-time market data.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pandas as pd

from vestry.agents.quant.engines.models import MacroContext
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.agents.scout.sources import AsyncMarketDataClient

logger = get_logger(__name__)

# Fallback imports for direct data access
try:
    import yfinance as yf
except ImportError:
    yf = None

try:
    from openbb import obb
except ImportError:
    obb = None


class MarketDataEngine:
    """Unified market data interface - bridges Scout's OpenBB capabilities."""

    # Common currencies for FX rate fetching
    COMMON_CURRENCIES = ["USD", "EUR", "GBP", "JPY", "CNY", "SGD", "AUD", "CAD", "CHF"]

    def __init__(self, scout_sources: AsyncMarketDataClient | None = None):
        """
        Initialize market data engine.

        Args:
            scout_sources: Optional Scout market data client (for dependency injection)
        """
        self.scout = scout_sources
        self._fx_cache: dict[str, dict[str, float]] = {}
        self._returns_cache: dict[str, pd.DataFrame] = {}
        self._cache_timestamp: datetime | None = None
        self._cache_ttl_seconds = 3600  # 1 hour

    def _is_cache_valid(self) -> bool:
        """Check if cache is still valid."""
        if self._cache_timestamp is None:
            return False
        return datetime.now() - self._cache_timestamp < timedelta(seconds=self._cache_ttl_seconds)

    async def get_fx_rates(
        self, base_currency: str = "HKD", *, allow_fallback: bool = True
    ) -> dict[str, float]:
        """
        Get real-time FX rates from OpenBB/yfinance.

        Falls back to cached values or hardcoded rates if unavailable.

        Args:
            base_currency: Base currency code (default: HKD)

        Returns:
            Dictionary of currency -> rate (vs base)
        """
        # Check cache first
        if self._is_cache_valid() and base_currency in self._fx_cache:
            return self._fx_cache[base_currency]

        fx_rates: dict[str, float] = {}

        # Try Scout's market data client first
        if self.scout:
            try:
                # Fetch via Scout's snapshot method for each currency pair
                pairs = [f"{base_currency}{curr}" for curr in self.COMMON_CURRENCIES if curr != base_currency]
                snapshots = await self.scout.snapshot(pairs)

                for pair, snapshot in snapshots.items():
                    if snapshot and snapshot.price > 0:
                        # Extract target currency from pair
                        target = pair.replace(base_currency, "")
                        fx_rates[target] = snapshot.price
            except Exception as e:
                logger.debug("market_data_scout_fx_error", error=str(e))

        # Fallback: Direct yfinance access
        if not fx_rates and yf:
            fx_rates = await asyncio.to_thread(self._fetch_fx_yfinance, base_currency)

        # Fallback: Hardcoded rates (last resort)
        if allow_fallback and not fx_rates:
            fx_rates = self._get_fallback_rates(base_currency)

        # Update cache
        self._fx_cache[base_currency] = fx_rates
        self._cache_timestamp = datetime.now()

        return fx_rates

    async def get_fx_pair_rate(
        self,
        base_currency: str,
        quote_currency: str,
        *,
        allow_fallback: bool = True,
    ) -> float | None:
        """Fetch one FX pair as quote currency units per one base currency unit."""
        base = base_currency.strip().upper()
        quote = quote_currency.strip().upper()
        if base == quote:
            return 1.0

        if self.scout:
            try:
                snapshots = await self.scout.snapshot([f"{base}{quote}"])
                snapshot = snapshots.get(f"{base}{quote}")
                if snapshot and snapshot.price > 0:
                    return float(snapshot.price)
            except Exception as e:
                logger.debug("market_data_scout_fx_pair_error", error=str(e))

        if yf:
            rate = await asyncio.to_thread(self._fetch_fx_pair_yfinance, base, quote)
            if rate is not None:
                return rate

        if allow_fallback:
            rates = await self.get_fx_rates(base, allow_fallback=True)
            rate = rates.get(quote)
            if rate is not None and rate > 0:
                return float(rate)
        return None

    async def get_historical_fx_pair_rates(
        self,
        base_currency: str,
        quote_currency: str,
        *,
        as_of_dates: tuple[date, ...],
        max_lookback_days: int = 7,
    ) -> dict[date, float]:
        """Return dated FX closes without substituting a current quote.

        One bounded yfinance request covers the requested date range. Weekend
        and market-holiday dates may use the nearest prior close, but never a
        future close and never one older than ``max_lookback_days``.
        """

        base = base_currency.strip().upper()
        quote = quote_currency.strip().upper()
        requested_dates = tuple(sorted(set(as_of_dates)))
        if not requested_dates:
            return {}
        if base == quote:
            return dict.fromkeys(requested_dates, 1.0)
        if not yf:
            return {}
        return await asyncio.to_thread(
            self._fetch_historical_fx_pair_yfinance,
            base,
            quote,
            requested_dates,
            max_lookback_days,
        )

    def _fetch_historical_fx_pair_yfinance(
        self,
        base_currency: str,
        quote_currency: str,
        as_of_dates: tuple[date, ...],
        max_lookback_days: int,
    ) -> dict[date, float]:
        """Fetch direct/inverse historical closes for specific calendar dates."""

        if not yf or not as_of_dates:
            return {}

        start = min(as_of_dates) - timedelta(days=max_lookback_days)
        # yfinance treats ``end`` as exclusive.
        end = max(as_of_dates) + timedelta(days=1)

        def closes_for(pair: str) -> dict[date, float]:
            try:
                history = yf.Ticker(pair).history(
                    start=start.isoformat(),
                    end=end.isoformat(),
                    auto_adjust=False,
                )
            except Exception:
                return {}
            if history.empty or "Close" not in history:
                return {}
            closes: dict[date, float] = {}
            for index, value in history["Close"].dropna().items():
                try:
                    close = float(value)
                    observed_on = index.date()
                except (AttributeError, TypeError, ValueError):
                    continue
                if close > 0:
                    closes[observed_on] = close
            return closes

        def resolve(
            closes: dict[date, float],
            *,
            invert: bool,
            unresolved: set[date],
        ) -> dict[date, float]:
            resolved: dict[date, float] = {}
            available = sorted(closes)
            for requested in unresolved:
                eligible = [
                    observed
                    for observed in available
                    if requested - timedelta(days=max_lookback_days)
                    <= observed
                    <= requested
                ]
                if not eligible:
                    continue
                close = closes[max(eligible)]
                resolved[requested] = (1.0 / close) if invert else close
            return resolved

        unresolved = set(as_of_dates)
        result = resolve(
            closes_for(f"{base_currency}{quote_currency}=X"),
            invert=False,
            unresolved=unresolved,
        )
        unresolved.difference_update(result)
        if unresolved:
            result.update(
                resolve(
                    closes_for(f"{quote_currency}{base_currency}=X"),
                    invert=True,
                    unresolved=unresolved,
                )
            )
        return result

    def _fetch_fx_pair_yfinance(self, base_currency: str, quote_currency: str) -> float | None:
        """Fetch one FX pair through yfinance, trying inverse when needed."""
        if not yf:
            return None

        pairs = (
            (f"{base_currency}{quote_currency}=X", False),
            (f"{quote_currency}{base_currency}=X", True),
        )
        for pair, invert in pairs:
            try:
                ticker = yf.Ticker(pair)
                hist = ticker.history(period="1d")
                if hist.empty:
                    continue
                close = float(hist["Close"].iloc[-1])
                if close <= 0:
                    continue
                return (1.0 / close) if invert else close
            except Exception:
                continue
        return None

    def _fetch_fx_yfinance(self, base_currency: str) -> dict[str, float]:
        """Fetch FX rates using yfinance (sync, runs in thread)."""
        if not yf:
            return {}

        fx_rates: dict[str, float] = {}

        for target in self.COMMON_CURRENCIES:
            if target == base_currency:
                continue

            try:
                # Try base/target pair
                pair = f"{base_currency}{target}=X"
                ticker = yf.Ticker(pair)
                hist = ticker.history(period="1d")

                if not hist.empty:
                    fx_rates[target] = float(hist["Close"].iloc[-1])
                else:
                    # Try inverse pair
                    inverse_pair = f"{target}{base_currency}=X"
                    ticker = yf.Ticker(inverse_pair)
                    hist = ticker.history(period="1d")
                    if not hist.empty:
                        fx_rates[target] = 1.0 / float(hist["Close"].iloc[-1])
            except Exception:
                continue

        return fx_rates

    def _get_fallback_rates(self, base_currency: str) -> dict[str, float]:
        """
        Get fallback FX rates (approximate, for when real data unavailable).

        These are approximate rates as of late 2024. Used only as last resort.
        """
        # Rates vs USD (approximate)
        usd_rates = {
            "HKD": 7.78,
            "EUR": 0.92,
            "GBP": 0.79,
            "JPY": 150.0,
            "CNY": 7.2,
            "SGD": 1.34,
            "AUD": 1.53,
            "CAD": 1.36,
            "CHF": 0.88,
        }

        if base_currency == "USD":
            return {k: v for k, v in usd_rates.items() if k != "USD"}

        # Convert to base currency
        if base_currency not in usd_rates:
            return {}

        base_to_usd = usd_rates[base_currency]
        result = {}

        for curr, rate_vs_usd in usd_rates.items():
            if curr != base_currency:
                # base/target = (base/USD) / (target/USD)
                result[curr] = base_to_usd / rate_vs_usd

        result["USD"] = 1.0 / base_to_usd
        return result

    async def get_macro_indicators(self) -> MacroContext:
        """
        Get macroeconomic indicators from OpenBB (via Scout).

        Returns:
            MacroContext with inflation, risk-free rate, GDP, FX rates
        """
        if self.scout:
            try:
                macro_data = await self.scout.fetch_macro_data()
                return MacroContext(
                    inflation_rate=macro_data.get("cpi_latest"),
                    risk_free_rate=macro_data.get("treasury_10y"),
                    gdp_growth=macro_data.get("gdp_latest"),
                    fx_rates={},
                )
            except Exception as e:
                logger.debug("market_data_macro_error", error=str(e))

        # Fallback: Direct OpenBB access
        if obb:
            return await asyncio.to_thread(self._fetch_macro_openbb)

        # Last resort: Default values
        return MacroContext(
            inflation_rate=0.025,  # 2.5% default inflation
            risk_free_rate=0.045,  # 4.5% treasury yield
            gdp_growth=0.02,  # 2% GDP growth
            fx_rates={},
        )

    def _fetch_macro_openbb(self) -> MacroContext:
        """Fetch macro indicators using OpenBB (sync, runs in thread)."""
        if not obb:
            return MacroContext()

        data: dict[str, Any] = {}

        try:
            # CPI
            try:
                cpi = obb.economy.cpi(country="united_states").to_df()
                if not cpi.empty:
                    data["cpi"] = float(cpi.iloc[-1].get("value", 0.0))
            except Exception:
                pass

            # Treasury rates
            try:
                rates = obb.fixedincome.government.treasury_rates().to_df()
                if not rates.empty and "10y" in rates.columns:
                    data["treasury"] = float(rates.iloc[-1]["10y"])
            except Exception:
                pass

        except Exception as e:
            logger.debug("market_data_openbb_macro_error", error=str(e))

        return MacroContext(
            inflation_rate=data.get("cpi"),
            risk_free_rate=data.get("treasury"),
            gdp_growth=None,
            fx_rates={},
        )

    async def get_historical_returns(
        self, tickers: list[str], period: str = "5y"
    ) -> pd.DataFrame:
        """
        Get historical returns for portfolio risk calculation.

        Args:
            tickers: List of ticker symbols
            period: Period string (e.g., "5y", "1y")

        Returns:
            DataFrame with historical returns (columns = tickers, index = dates)
        """
        if not tickers:
            return pd.DataFrame()

        # Check cache
        cache_key = f"{','.join(sorted(tickers))}_{period}"
        if self._is_cache_valid() and cache_key in self._returns_cache:
            return self._returns_cache[cache_key]

        # Fetch historical prices via yfinance (most reliable for historical data)
        returns_df = await asyncio.to_thread(self._fetch_historical_yfinance, tickers, period)

        # Cache result
        if not returns_df.empty:
            self._returns_cache[cache_key] = returns_df
            self._cache_timestamp = datetime.now()

        return returns_df

    def _fetch_historical_yfinance(self, tickers: list[str], period: str) -> pd.DataFrame:
        """Fetch historical prices and compute returns using yfinance."""
        if not yf:
            return pd.DataFrame()

        try:
            # Download all tickers at once (more efficient)
            data = yf.download(tickers, period=period, progress=False)

            if data.empty:
                return pd.DataFrame()

            # Extract close prices
            if len(tickers) == 1:
                prices = data["Close"].to_frame(name=tickers[0])
            else:
                prices = data["Close"]

            # Calculate daily returns
            returns = prices.pct_change().dropna()

            return returns
        except Exception as e:
            logger.debug("market_data_historical_error", error=str(e))
            return pd.DataFrame()

    async def get_crisis_scenario(
        self, scenario: str, tickers: list[str] | None = None
    ) -> pd.DataFrame:
        """
        Get historical crisis scenario data for stress testing.

        Args:
            scenario: Scenario name ("2008_gfc", "2020_covid", "2022_rate_hike")
            tickers: Optional list of tickers to fetch. If None, uses default portfolio.

        Returns:
            DataFrame with historical returns during crisis period
        """
        date_ranges = {
            "2008_gfc": ("2008-09-01", "2009-03-31"),
            "2020_covid": ("2020-02-01", "2020-04-30"),
            "2022_rate_hike": ("2022-01-01", "2022-12-31"),
        }

        if scenario not in date_ranges:
            return pd.DataFrame()

        start, end = date_ranges[scenario]

        # Use provided tickers or default diversified portfolio
        if not tickers:
            tickers = ["SPY", "TLT", "GLD", "VNQ"]  # Stocks, Bonds, Gold, REITs
        
        # Add common proxies if user tickers are too specialized
        # This ensures we have fallback data for unknown tickers
        extended_tickers = list(set(tickers + ["SPY"]))  # Always include SPY as fallback

        return await asyncio.to_thread(self._fetch_crisis_yfinance, extended_tickers, start, end)

    def _fetch_crisis_yfinance(
        self, tickers: list[str], start: str, end: str
    ) -> pd.DataFrame:
        """Fetch crisis period data using yfinance."""
        if not yf:
            return pd.DataFrame()

        try:
            data = yf.download(tickers, start=start, end=end, progress=False)

            if data.empty:
                return pd.DataFrame()

            # Extract close prices
            if len(tickers) == 1:
                prices = data["Close"].to_frame(name=tickers[0])
            else:
                prices = data["Close"]

            # Calculate daily returns
            returns = prices.pct_change().dropna()

            return returns
        except Exception as e:
            logger.debug("market_data_crisis_error", error=str(e), scenario=f"{start}_to_{end}")
            return pd.DataFrame()
