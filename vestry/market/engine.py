"""Canonical provider-backed market-data engine."""

from __future__ import annotations

import asyncio
import math
from bisect import bisect_right
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from curl_cffi.requests.exceptions import Timeout as CurlTimeout

from vestry.infrastructure.clients.openbb_macro import fetch_openbb_macro_payload
from vestry.logging import get_logger
from vestry.market.models import DatedFxRate, FxRateSnapshot, MacroContext

if TYPE_CHECKING:
    import pandas as pd


def _empty_price_history() -> pd.DataFrame:
    # Even an empty request must keep the first pandas import off the event loop.
    import pandas as pd

    return pd.DataFrame()


logger = get_logger(__name__)


def _macro_context_from_provider_payload(payload: dict[str, Any]) -> MacroContext:
    raw_observations = payload.get("observations")
    observations = raw_observations if isinstance(raw_observations, list) else []
    observed_metrics = {
        str(item.get("metric_id")) for item in observations if isinstance(item, dict)
    }
    available_count = len(observed_metrics)
    provider = str(payload.get("provider") or "openbb").strip().lower()
    if available_count and provider != "openbb":
        raise RuntimeError(f"unsupported macro provider: {provider}")
    source_issues = list(payload.get("source_issues") or [])
    issue_by_metric = {
        "inflation_rate": "missing_inflation_rate",
        "risk_free_rate": "missing_risk_free_rate",
        "gdp_growth": "missing_gdp_growth",
    }
    for metric_id, issue in issue_by_metric.items():
        if metric_id not in observed_metrics and issue not in source_issues:
            source_issues.append(issue)
    return MacroContext(
        observations=observations,
        source="openbb" if available_count else "unavailable",
        retrieved_at=str(payload.get("retrieved_at") or datetime.now(UTC).isoformat()),
        source_issues=source_issues,
    )


_FX_PROVIDER_TIMEOUT_SECONDS = 5.0


def _unavailable_fx_pair(base: str, quote: str, reason: str) -> FxRateSnapshot:
    return FxRateSnapshot(
        base_currency=base,
        quote_currency=quote,
        availability="unavailable",
        source="yfinance",
        retrieved_at=datetime.now(UTC).isoformat(),
        source_issues=[reason],
    )


class MarketDataEngine:
    """Unified market-data interface over Vestry's supported providers."""

    def __init__(self) -> None:
        """Initialize process-local caches and provider single-flight state."""
        self._fx_inflight: dict[tuple[object, ...], asyncio.Task[Any]] = {}
        self._fx_inflight_lock = asyncio.Lock()
        self._price_history_cache: dict[str, tuple[datetime, pd.DataFrame]] = {}
        self._price_history_inflight: dict[str, asyncio.Task[pd.DataFrame]] = {}
        self._price_history_lock = asyncio.Lock()
        # Quotes and the latest daily candle should refresh more frequently than
        # portfolio-risk inputs. Repeated callers within one chat run still
        # share one provider request through ``_price_history_inflight``.
        self._price_history_ttl_seconds = 300

    async def _fx_singleflight[ResultT](
        self,
        key: tuple[object, ...],
        operation: Callable[[], Awaitable[ResultT]],
    ) -> ResultT:
        """Share the provider operation until its network requests finish."""

        async with self._fx_inflight_lock:
            task = self._fx_inflight.get(key)
            if task is None:

                async def run() -> ResultT:
                    try:
                        return await operation()
                    finally:
                        current_task = asyncio.current_task()
                        async with self._fx_inflight_lock:
                            if self._fx_inflight.get(key) is current_task:
                                self._fx_inflight.pop(key, None)

                task = asyncio.create_task(run(), name=f"fx-provider-{key[0]}")
                self._fx_inflight[key] = task
        # A yfinance history read includes timezone, cookie and retry requests.
        # Bound the caller's wait, keeping the real worker registered until it ends.
        async with asyncio.timeout(_FX_PROVIDER_TIMEOUT_SECONDS):
            return await asyncio.shield(task)

    async def get_fx_pair_rate(
        self, base_currency: str, quote_currency: str
    ) -> FxRateSnapshot:
        """Retrieve only the requested pair; never cache a past failure or quote."""
        base = base_currency.strip().upper()
        quote = quote_currency.strip().upper()
        if any(
            len(code) != 3 or not code.isascii() or not code.isalpha()
            for code in (base, quote)
        ):
            raise ValueError("FX currencies must be three-letter ISO codes")
        if base == quote:
            return await self._get_fx_pair_rate_uncached(base, quote)
        try:
            return await self._fx_singleflight(
                ("current", base, quote),
                lambda: self._get_fx_pair_rate_uncached(base, quote),
            )
        except TimeoutError:
            return _unavailable_fx_pair(base, quote, "fx_provider_timeout")

    async def _get_fx_pair_rate_uncached(self, base: str, quote: str) -> FxRateSnapshot:
        if base == quote:
            now = datetime.now(UTC)
            return FxRateSnapshot(
                base_currency=base,
                quote_currency=quote,
                rate=1.0,
                rate_as_of=now.date().isoformat(),
                availability="available",
                source="identity",
                retrieved_at=now.isoformat(),
            )
        try:
            observation = await asyncio.to_thread(
                self._fetch_fx_pair_yfinance, base, quote
            )
        except (TimeoutError, CurlTimeout):
            return _unavailable_fx_pair(base, quote, "fx_provider_timeout")
        except Exception:
            logger.warning(
                "fx_pair_provider_failed", base=base, quote=quote, exc_info=True
            )
            return _unavailable_fx_pair(base, quote, "fx_provider_error")
        if observation is None:
            return _unavailable_fx_pair(base, quote, "fx_pair_unavailable")
        return FxRateSnapshot(
            base_currency=base,
            quote_currency=quote,
            rate=observation[0],
            rate_as_of=observation[1],
            availability="available",
            source="yfinance",
            retrieved_at=datetime.now(UTC).isoformat(),
        )

    async def get_historical_fx_pair_rates(
        self,
        base_currency: str,
        quote_currency: str,
        *,
        as_of_dates: tuple[date, ...],
        max_lookback_days: int = 7,
    ) -> dict[date, DatedFxRate]:
        """Map each requested valuation date to its eligible provider close.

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
            return {day: DatedFxRate(day, 1.0) for day in requested_dates}
        try:
            return await self._fx_singleflight(
                ("historical", base, quote, requested_dates, max_lookback_days),
                lambda: asyncio.to_thread(
                    self._fetch_historical_fx_pair_yfinance,
                    base,
                    quote,
                    requested_dates,
                    max_lookback_days,
                ),
            )
        except TimeoutError:
            return {}

    def _fetch_historical_fx_pair_yfinance(
        self,
        base_currency: str,
        quote_currency: str,
        as_of_dates: tuple[date, ...],
        max_lookback_days: int,
    ) -> dict[date, DatedFxRate]:
        """Fetch direct/inverse historical closes for specific calendar dates."""

        if not as_of_dates:
            return {}

        import yfinance as yf

        start = min(as_of_dates) - timedelta(days=max_lookback_days)
        # yfinance treats ``end`` as exclusive.
        end = max(as_of_dates) + timedelta(days=1)

        def closes_for(pair: str) -> dict[date, float]:
            try:
                history = yf.Ticker(pair).history(
                    start=start.isoformat(),
                    end=end.isoformat(),
                    auto_adjust=False,
                    timeout=_FX_PROVIDER_TIMEOUT_SECONDS,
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
                if math.isfinite(close) and close > 0:
                    closes[observed_on] = close
            return closes

        def resolve(
            closes: dict[date, float],
            *,
            invert: bool,
            unresolved: set[date],
        ) -> dict[date, DatedFxRate]:
            resolved: dict[date, DatedFxRate] = {}
            available = sorted(closes)
            for requested in unresolved:
                end = bisect_right(available, requested)
                if end == 0:
                    continue
                observed = available[end - 1]
                if (requested - observed).days <= max_lookback_days:
                    resolved[requested] = DatedFxRate(
                        observed, closes[observed], inverted=invert
                    )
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
    ) -> tuple[float, str] | None:
        """Read a direct quote, or invert its provider-quoted reciprocal."""
        import pandas as pd
        import yfinance as yf
        from yfinance.exceptions import YFPricesMissingError, YFTzMissingError

        pairs = (
            (f"{base_currency}{quote_currency}=X", False),
            (f"{quote_currency}{base_currency}=X", True),
        )
        for pair, invert in pairs:
            try:
                hist = yf.Ticker(pair).history(
                    period="1d", timeout=_FX_PROVIDER_TIMEOUT_SECONDS, raise_errors=True
                )
            except (YFPricesMissingError, YFTzMissingError):
                continue
            if hist.empty:
                continue
            close = float(hist["Close"].iloc[-1])
            if not math.isfinite(close) or close <= 0:
                continue
            return (1.0 / close if invert else close), pd.Timestamp(
                hist.index[-1]
            ).date().isoformat()
        return None

    async def get_macro_indicators(self) -> MacroContext:
        """
        Get current macroeconomic indicators directly from OpenBB.

        Returns:
            MacroContext with inflation, risk-free rate, and GDP growth
        """
        return await asyncio.to_thread(self._fetch_macro_openbb)

    def _fetch_macro_openbb(self) -> MacroContext:
        """Fetch macro indicators using OpenBB (sync, runs in thread)."""
        from openbb import obb

        return _macro_context_from_provider_payload(fetch_openbb_macro_payload(obb))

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
            return await asyncio.to_thread(_empty_price_history)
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

                async def run() -> pd.DataFrame:
                    try:
                        frame = await asyncio.to_thread(
                            self._fetch_price_history_yfinance,
                            list(normalized),
                            period,
                        )
                        if not frame.empty:
                            async with self._price_history_lock:
                                self._price_history_cache[cache_key] = (
                                    datetime.now(),
                                    frame.copy(),
                                )
                        return frame
                    finally:
                        current_task = asyncio.current_task()
                        async with self._price_history_lock:
                            if (
                                self._price_history_inflight.get(cache_key)
                                is current_task
                            ):
                                self._price_history_inflight.pop(cache_key, None)

                task = asyncio.create_task(run())
                self._price_history_inflight[cache_key] = task

        frame = await asyncio.shield(task)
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
        # get_price_history has already loaded pandas in its worker.
        import pandas as pd

        retrieved_at = datetime.now(UTC).isoformat()
        if prices.empty:
            return {
                "requested_tickers": tickers,
                "period": period,
                "market_data": {},
                "history_summary": {},
                "series": {},
                "availability": "unavailable",
                "source": "unavailable",
                "retrieved_at": retrieved_at,
                "source_issues": ["quote_provider_unavailable"],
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

        missing_tickers = [ticker for ticker in tickers if ticker not in market_data]
        if not market_data:
            return {
                "requested_tickers": tickers,
                "period": period,
                "market_data": {},
                "history_summary": {},
                "series": {},
                "availability": "unavailable",
                "source": "unavailable",
                "retrieved_at": retrieved_at,
                "source_issues": [
                    f"quote_provider_missing:{ticker}" for ticker in missing_tickers
                ],
            }
        return {
            "requested_tickers": tickers,
            "period": period,
            "market_data": market_data,
            "history_summary": history_summary,
            "series": series_payload,
            "availability": "partial" if missing_tickers else "available",
            "source": "yfinance",
            "retrieved_at": retrieved_at,
            "source_issues": [
                f"quote_provider_missing:{ticker}" for ticker in missing_tickers
            ],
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
        import pandas as pd
        import yfinance as yf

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
