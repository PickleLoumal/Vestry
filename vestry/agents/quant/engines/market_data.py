"""
Market Data Engine: Bridge to Scout's OpenBB integration.

Replaces hardcoded DEFAULT_RATES with real-time market data.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, TypeVar

import pandas as pd

from vestry.agents.quant.engines.models import MacroContext
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.agents.scout.sources import AsyncMarketDataClient

logger = get_logger(__name__)

_FX_PROVIDER_TIMEOUT_SECONDS = 5.0
_FXResult = TypeVar("_FXResult")
_fx_inflight: dict[tuple[object, ...], asyncio.Task[Any]] = {}
_fx_inflight_lock = asyncio.Lock()


async def _bounded_fx_singleflight(
    key: tuple[object, ...],
    operation: Callable[[], Awaitable[_FXResult]],
    *,
    timeout_value: _FXResult,
) -> _FXResult:
    """Share one bounded FX provider call across concurrent request sessions."""

    async with _fx_inflight_lock:
        task = _fx_inflight.get(key)
        if task is None:

            async def run() -> _FXResult:
                try:
                    async with asyncio.timeout(_FX_PROVIDER_TIMEOUT_SECONDS):
                        return await operation()
                except TimeoutError:
                    logger.warning("market_data_fx_timeout", key=key)
                    return timeout_value
                finally:
                    current_task = asyncio.current_task()
                    async with _fx_inflight_lock:
                        if _fx_inflight.get(key) is current_task:
                            _fx_inflight.pop(key, None)

            task = asyncio.create_task(run(), name=f"fx-provider-{key[0]}")
            _fx_inflight[key] = task
    return await asyncio.shield(task)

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
        self._price_history_cache: dict[str, tuple[datetime, pd.DataFrame]] = {}
        self._price_history_inflight: dict[str, asyncio.Task[pd.DataFrame]] = {}
        self._price_history_lock = asyncio.Lock()
        self._cache_timestamp: datetime | None = None
        self._cache_ttl_seconds = 3600  # 1 hour
        # Quotes and the latest daily candle should refresh more frequently than
        # portfolio-risk inputs. Repeated callers within one chat run still
        # share one provider request through ``_price_history_inflight``.
        self._price_history_ttl_seconds = 300

    def _is_cache_valid(self) -> bool:
        """Check if cache is still valid."""
        if self._cache_timestamp is None:
            return False
        return datetime.now() - self._cache_timestamp < timedelta(
            seconds=self._cache_ttl_seconds
        )

    async def get_fx_rates(
        self, base_currency: str, *, allow_fallback: bool = True
    ) -> dict[str, float]:
        """
        Get real-time FX rates from OpenBB/yfinance.

        Falls back to cached values or hardcoded rates if unavailable.

        Args:
            base_currency: Base currency code supplied from Settings by the caller.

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
                pairs = [
                    f"{base_currency}{curr}"
                    for curr in self.COMMON_CURRENCIES
                    if curr != base_currency
                ]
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

        return await _bounded_fx_singleflight(
            ("current", base, quote),
            lambda: self._get_fx_pair_rate_uncached(
                base,
                quote,
                allow_fallback=allow_fallback,
            ),
            timeout_value=None,
        )

    async def _get_fx_pair_rate_uncached(
        self,
        base: str,
        quote: str,
        *,
        allow_fallback: bool,
    ) -> float | None:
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
        return await _bounded_fx_singleflight(
            ("historical", base, quote, requested_dates, max_lookback_days),
            lambda: asyncio.to_thread(
                self._fetch_historical_fx_pair_yfinance,
                base,
                quote,
                requested_dates,
                max_lookback_days,
            ),
            timeout_value={},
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

    def _fetch_fx_pair_yfinance(
        self, base_currency: str, quote_currency: str
    ) -> float | None:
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
            openbb_context = await asyncio.to_thread(self._fetch_macro_openbb)
            if any(
                value is not None
                for value in (
                    openbb_context.inflation_rate,
                    openbb_context.risk_free_rate,
                    openbb_context.gdp_growth,
                )
            ):
                return openbb_context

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

        def provider_percent_to_ratio(value: Any) -> float | None:
            try:
                number = float(value)
            except (TypeError, ValueError):
                return None
            return number / 100 if math.isfinite(number) else None

        try:
            cpi = obb.economy.cpi(
                country="united_states",
                transform="yoy",
            ).to_df()
            if not cpi.empty:
                data["cpi"] = provider_percent_to_ratio(cpi.iloc[-1].get("value"))
        except Exception as exc:
            logger.debug("market_data_openbb_cpi_error", error=str(exc))

        try:
            rates = obb.fixedincome.government.treasury_rates().to_df()
            if not rates.empty:
                data["treasury"] = provider_percent_to_ratio(
                    rates.iloc[-1].get("year_10")
                )
        except Exception as exc:
            logger.debug("market_data_openbb_treasury_error", error=str(exc))

        try:
            gdp = obb.economy.gdp.real(country="united_states").to_df()
            if not gdp.empty:
                data["gdp"] = provider_percent_to_ratio(
                    gdp.iloc[-1].get("real_growth_yoy")
                )
        except Exception as exc:
            logger.debug("market_data_openbb_gdp_error", error=str(exc))

        return MacroContext(
            inflation_rate=data.get("cpi"),
            risk_free_rate=data.get("treasury"),
            gdp_growth=data.get("gdp"),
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

        # Reuse the same price-history seam as user-facing quote/history tools.
        # This avoids a second Yahoo request when risk analysis follows a market
        # lookup in the same process.
        prices = await self.get_price_history(tickers=tickers, period=period)
        returns_df = (
            prices.pct_change(fill_method=None).dropna()
            if not prices.empty
            else pd.DataFrame()
        )

        # Cache result
        if not returns_df.empty:
            self._returns_cache[cache_key] = returns_df
            self._cache_timestamp = datetime.now()

        return returns_df

    async def get_price_history(
        self,
        *,
        tickers: list[str],
        period: str,
    ) -> pd.DataFrame:
        """Return adjusted-close history through one cached, single-flight seam."""

        normalized = tuple(
            dict.fromkeys(
                str(ticker).strip().upper() for ticker in tickers if str(ticker).strip()
            )
        )
        if not normalized:
            return pd.DataFrame()
        cache_key = f"{','.join(sorted(normalized))}_{period}"
        now = datetime.now()

        async with self._price_history_lock:
            cached = self._price_history_cache.get(cache_key)
            if cached is not None:
                cached_at, frame = cached
                if now - cached_at < timedelta(seconds=self._price_history_ttl_seconds):
                    return frame.copy()
                self._price_history_cache.pop(cache_key, None)

            task = self._price_history_inflight.get(cache_key)
            if task is None:
                task = asyncio.create_task(
                    asyncio.to_thread(
                        self._fetch_price_history_yfinance,
                        list(normalized),
                        period,
                    )
                )
                self._price_history_inflight[cache_key] = task

        try:
            frame = await asyncio.shield(task)
        finally:
            async with self._price_history_lock:
                if self._price_history_inflight.get(cache_key) is task and task.done():
                    self._price_history_inflight.pop(cache_key, None)

        if not frame.empty:
            async with self._price_history_lock:
                self._price_history_cache[cache_key] = (datetime.now(), frame.copy())
        return frame.copy()

    async def get_quote_history(
        self,
        *,
        tickers: list[str],
        period: str = "3mo",
    ) -> dict[str, Any]:
        """Fetch quote and trend data together, backed by one price request.

        The returned interface deliberately separates compact ``market_data`` /
        ``history_summary`` values (for fact extraction) from ``series`` (for
        charting). Callers do not need to know which provider or cache served it.
        """

        prices = await self.get_price_history(tickers=tickers, period=period)
        if prices.empty:
            return {
                "period": period,
                "market_data": {},
                "history_summary": {},
                "series": {},
                "source": "Yahoo Finance",
            }

        market_data: dict[str, dict[str, Any]] = {}
        history_summary: dict[str, dict[str, Any]] = {}
        series_payload: dict[str, list[dict[str, Any]]] = {}
        for ticker in tickers:
            symbol = str(ticker).strip().upper()
            if not symbol or symbol not in prices.columns:
                continue
            closes = pd.to_numeric(prices[symbol], errors="coerce").dropna()
            if closes.empty:
                continue

            latest = float(closes.iloc[-1])
            previous = float(closes.iloc[-2]) if len(closes) > 1 else None
            first = float(closes.iloc[0])
            change_percent = (
                ((latest / previous) - 1.0) * 100.0
                if previous is not None and previous > 0
                else None
            )
            period_return = ((latest / first) - 1.0) * 100.0 if first > 0 else None
            drawdowns = (closes / closes.cummax() - 1.0) * 100.0
            quote_currency = self._infer_quote_currency(symbol)
            as_of = closes.index[-1].date().isoformat()
            start_date = closes.index[0].date().isoformat()

            market_data[symbol] = {
                "price": latest,
                "currency": quote_currency,
                "change_percent": change_percent,
                "as_of": as_of,
                "source_url": f"https://finance.yahoo.com/quote/{symbol}",
            }
            history_summary[symbol] = {
                "period": period,
                "start_date": start_date,
                "as_of": as_of,
                "start_price": first,
                "end_price": latest,
                "period_return_percent": period_return,
                "period_high": float(closes.max()),
                "period_low": float(closes.min()),
                "max_drawdown_percent": float(drawdowns.min()),
                "observation_count": len(closes),
                "currency": quote_currency,
            }
            series_payload[symbol] = [
                {"date": index.date().isoformat(), "close": float(value)}
                for index, value in closes.items()
            ]

        return {
            "period": period,
            "market_data": market_data,
            "history_summary": history_summary,
            "series": series_payload,
            "source": "Yahoo Finance",
        }

    @staticmethod
    def _infer_quote_currency(ticker: str) -> str:
        if "-" in ticker:
            suffix = ticker.rsplit("-", 1)[-1]
            if len(suffix) == 3 and suffix.isalpha():
                return suffix
        if ticker.endswith("=X") and len(ticker) >= 8:
            return ticker[-5:-2]
        return "USD"

    def _fetch_price_history_yfinance(
        self,
        tickers: list[str],
        period: str,
    ) -> pd.DataFrame:
        """Download close prices once for quote, trend, and return callers."""

        if not yf:
            return pd.DataFrame()
        try:
            data = yf.download(
                tickers,
                period=period,
                progress=False,
                auto_adjust=False,
                threads=True,
                timeout=10,
            )
            if data.empty or "Close" not in data:
                return pd.DataFrame()
            closes = data["Close"]
            if isinstance(closes, pd.Series):
                closes = closes.to_frame(name=tickers[0])
            elif len(tickers) == 1 and len(closes.columns) == 1:
                closes = closes.rename(columns={closes.columns[0]: tickers[0]})
            closes.columns = [str(column).upper() for column in closes.columns]
            return closes.sort_index().dropna(how="all")
        except Exception as exc:
            logger.warning(
                "market_price_history_fetch_failed",
                tickers=tickers,
                period=period,
                error=str(exc),
            )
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
        extended_tickers = list(
            set(tickers + ["SPY"])
        )  # Always include SPY as fallback

        return await asyncio.to_thread(
            self._fetch_crisis_yfinance, extended_tickers, start, end
        )

    def _fetch_crisis_yfinance(
        self, tickers: list[str], start: str, end: str
    ) -> pd.DataFrame:
        """Fetch crisis period data using yfinance."""
        if not yf:
            return pd.DataFrame()

        try:
            data = yf.download(
                tickers,
                start=start,
                end=end,
                progress=False,
                timeout=3,
            )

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
            logger.debug(
                "market_data_crisis_error", error=str(e), scenario=f"{start}_to_{end}"
            )
            return pd.DataFrame()
