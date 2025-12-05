"""
Data source clients for Scout.
Implements Resiliency (Retries) and Async IO.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Sequence
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

# Fallback search
try:
    from duckduckgo_search import DDGS
except ImportError:
    DDGS = None

from .models import MarketDataSnapshot, SearchResult

try:
    import yfinance as yf  # type: ignore
except Exception:
    yf = None

try:
    from openbb import obb  # type: ignore
except ImportError:
    obb = None


class AsyncTavilyClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        max_results: int = 5,
    ):
        self.api_key = api_key or os.getenv("TAVILY_API_KEY")
        self.base_url = base_url or os.getenv(
            "TAVILY_BASE_URL", "https://api.tavily.com/search"
        )
        self.max_results = max_results
        self.client = httpx.AsyncClient(timeout=15.0)

    async def close(self):
        await self.client.aclose()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(
            (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError)
        ),
    )
    async def search(
        self, queries: list[str], depth: str = "basic"
    ) -> list[SearchResult]:
        """
        Executes searches for multiple queries concurrently.
        """
        if not self.api_key:
            print("Warning: No TAVILY_API_KEY, falling back to DDG.")
            return await self._fallback_search(queries)

        tasks = [self._single_search(q, depth) for q in queries]
        results_list = await asyncio.gather(*tasks, return_exceptions=True)

        flattened: list[SearchResult] = []
        for res in results_list:
            if isinstance(res, list):
                flattened.extend(res)
            elif isinstance(res, Exception):
                print(f"Search error: {res}")

        # If Tavily failed completely (empty results), try fallback
        if not flattened and DDGS:
            return await self._fallback_search(queries)

        return flattened

    async def _single_search(self, query: str, depth: str) -> list[SearchResult]:
        payload = {
            "api_key": self.api_key,
            "query": query,
            "search_depth": "advanced" if depth == "deep" else "basic",
            "max_results": self.max_results,
        }

        resp = await self.client.post(self.base_url, json=payload)
        resp.raise_for_status()
        data = resp.json()

        cleaned: list[SearchResult] = []
        for entry in data.get("results", []):
            cleaned.append(
                SearchResult(
                    title=entry.get("title") or query,
                    url=entry.get("url") or "",
                    content=entry.get("content") or entry.get("snippet") or "",
                    score=float(entry.get("score", 0.0)),
                    source="tavily",
                )
            )
        return cleaned

    async def _fallback_search(self, queries: list[str]) -> list[SearchResult]:
        """DuckDuckGo fallback logic."""
        if not DDGS:
            return []

        print("Engaging DuckDuckGo fallback...")
        results = []

        # DDGS is synchronous, run in thread
        def run_ddg(q):
            try:
                with DDGS() as ddgs:
                    return list(ddgs.text(q, max_results=3))
            except Exception as e:
                print(f"DDG error: {e}")
                return []

        for q in queries:
            raw_res = await asyncio.to_thread(run_ddg, q)
            for r in raw_res:
                results.append(
                    SearchResult(
                        title=r.get("title", ""),
                        url=r.get("href", ""),
                        content=r.get("body", ""),
                        source="duckduckgo",
                    )
                )
        return results


class AsyncMarketDataClient:
    """
    Async wrapper around OpenBB and yfinance.
    Uses asyncio.to_thread for blocking calls.
    Supports: Equities, FX pairs, and single currencies.
    """

    # Common currency codes
    CURRENCY_CODES = {
        "USD",
        "EUR",
        "JPY",
        "GBP",
        "CNY",
        "HKD",
        "SGD",
        "AUD",
        "CAD",
        "CHF",
        "KRW",
        "TWD",
        "THB",
        "INR",
        "MXN",
        "BRL",
        "ZAR",
        "NZD",
        "SEK",
        "NOK",
        "DKK",
    }

    def __init__(self):
        pass

    async def snapshot(self, tickers: Sequence[str]) -> dict[str, MarketDataSnapshot]:
        if not tickers:
            return {}

        unique_tickers = list(set(tickers))
        tasks = [self._fetch_ticker_data(t) for t in unique_tickers]
        results = await asyncio.gather(*tasks)

        market_data: dict[str, MarketDataSnapshot] = {}
        for res in results:
            if res:
                market_data[res.ticker] = res
        return market_data

    async def _fetch_ticker_data(self, ticker: str) -> MarketDataSnapshot | None:
        # Use asyncio.to_thread inside the specific fetch methods if needed,
        # or wrap the entire synchronous fetch logic here
        return await self._fetch_async_wrapper(ticker)

    async def _fetch_async_wrapper(self, ticker: str) -> MarketDataSnapshot | None:
        """Wrapper to run sync fetch logic in a thread."""
        return await asyncio.to_thread(self._fetch_sync, ticker)

    def _classify_ticker(self, ticker: str) -> tuple[str, str, bool]:
        """
        Classify ticker type and normalize for different APIs.
        Returns: (original_ticker, yf_ticker, is_fx)

        Handles formats:
        - "JPY" -> "JPY=X"
        - "USDJPY" -> "USDJPY=X"
        - "USD-JPY" or "USD/JPY" -> "USDJPY=X"
        - "JPY=X" -> "JPY=X"
        """
        # Normalize: remove =X suffix, replace separators
        ticker_clean = (
            ticker.upper().replace("=X", "").replace("-", "").replace("/", "")
        )

        # Single currency (e.g., "JPY", "HKD") -> vs USD
        if ticker_clean in self.CURRENCY_CODES:
            return ticker, f"{ticker_clean}=X", True

        # Currency pair (e.g., "USDJPY", "EURUSD", or cleaned "USD-JPY" -> "USDJPY")
        if len(ticker_clean) == 6:
            base = ticker_clean[:3]
            quote = ticker_clean[3:]
            if base in self.CURRENCY_CODES and quote in self.CURRENCY_CODES:
                return ticker, f"{ticker_clean}=X", True

        # Handle "USD-JPY" format explicitly (7 chars with separator)
        if len(ticker) == 7 and ("-" in ticker or "/" in ticker):
            parts = ticker.upper().replace("/", "-").split("-")
            if (
                len(parts) == 2
                and parts[0] in self.CURRENCY_CODES
                and parts[1] in self.CURRENCY_CODES
            ):
                return ticker, f"{parts[0]}{parts[1]}=X", True

        # Already yfinance FX format
        if "=X" in ticker.upper():
            return ticker.replace("=X", ""), ticker.upper(), True

        # Equity
        return ticker, ticker, False

    def _fetch_sync(self, ticker: str) -> MarketDataSnapshot | None:
        original, yf_ticker, is_fx = self._classify_ticker(ticker)

        # ========== FX Path ==========
        if is_fx:
            # We'll handle the async/timeout logic for OpenBB inside _fetch_ticker_data wrapper
            # But since _fetch_sync is running in a thread, we can't await here easily
            # without redesigning.
            # Ideally, _fetch_sync should just call sync methods.
            # The timeout for OpenBB was causing the 30s hang.

            # Attempt OpenBB with a strict timeout? OpenBB calls are sync.
            # We rely on the wrapper to handle overall timeouts if we wanted,
            # or we skip OpenBB if it's known to be slow/broken for FX.

            # FAST FIX: Prefer yfinance for FX as it is generally faster/more reliable for free data
            result = self._fetch_fx_yfinance(original, yf_ticker)
            if result:
                return result

            # Only try OpenBB if yfinance fails
            result = self._fetch_fx_openbb(original, yf_ticker)
            if result:
                return result

        # ========== Equity Path ==========
        else:
            # 1. Try OpenBB Equity API
            result = self._fetch_equity_openbb(original)
            if result:
                return result

            # 2. Fallback to yfinance
            result = self._fetch_equity_yfinance(original)
            if result:
                return result

        return None

    def _fetch_fx_openbb(
        self, original: str, yf_ticker: str
    ) -> MarketDataSnapshot | None:
        """Fetch FX data via OpenBB currency module."""
        if not obb:
            return None

        # Parse currency pair
        pair = yf_ticker.replace("=X", "")
        if len(pair) == 3:
            # Single currency vs USD (e.g., "JPY" -> "USDJPY")
            symbol = f"USD{pair}"
        else:
            symbol = pair  # Already a pair like "USDJPY"

        # Try yfinance first (free, no API key needed), then paid providers
        providers = ["yfinance", "fmp", "polygon"]

        for provider in providers:
            try:
                # OpenBB v4: obb.currency.price.historical
                fx_data = obb.currency.price.historical(
                    symbol=symbol, provider=provider
                ).to_df()

                if not fx_data.empty:
                    last = fx_data.iloc[-1]
                    price = float(
                        last.get("close")
                        or last.get("adj_close")
                        or last.get("last")
                        or 0.0
                    )
                    if price > 0:
                        return MarketDataSnapshot(
                            ticker=original,
                            price=price,
                            currency=symbol[3:] if len(symbol) == 6 else "USD",
                            source=f"openbb_{provider}",
                        )
            except Exception as e:
                # Only print for non-credential errors
                if "credential" not in str(e).lower():
                    print(f"OpenBB FX {provider} error for {symbol}: {e}")
                continue

        return None

    def _fetch_fx_yfinance(
        self, original: str, yf_ticker: str
    ) -> MarketDataSnapshot | None:
        """Fetch FX data via yfinance."""
        if not yf:
            return None

        try:
            asset = yf.Ticker(yf_ticker)

            # Try history first (more reliable for FX)
            hist = asset.history(period="5d")
            if not hist.empty:
                price = float(hist["Close"].iloc[-1])
                if price > 0:
                    return MarketDataSnapshot(
                        ticker=original,
                        price=price,
                        currency="USD",  # FX quotes are typically vs USD
                        source="yfinance",
                    )

            # Fallback to fast_info
            info = asset.fast_info
            if hasattr(info, "last_price") and info.last_price:
                return MarketDataSnapshot(
                    ticker=original,
                    price=float(info.last_price),
                    currency="USD",
                    source="yfinance",
                )
        except Exception as e:
            print(f"yfinance FX error for {yf_ticker}: {e}")

        return None

    def _fetch_equity_openbb(self, ticker: str) -> MarketDataSnapshot | None:
        """Fetch equity data via OpenBB."""
        if not obb:
            return None

        try:
            quote_df = obb.equity.price.quote(
                symbol=ticker, provider="yfinance"
            ).to_df()
            if not quote_df.empty:
                row = quote_df.iloc[0]
                price = float(
                    row.get("last_price") or row.get("price") or row.get("close") or 0.0
                )
                if price > 0:
                    return MarketDataSnapshot(
                        ticker=ticker,
                        price=price,
                        currency=str(row.get("currency", "USD")),
                        pe_ratio=float(row.get("pe_ratio") or row.get("pe") or 0.0)
                        or None,
                        source="openbb",
                    )
        except Exception as e:
            print(f"OpenBB equity error for {ticker}: {e}")

        return None

    def _fetch_equity_yfinance(self, ticker: str) -> MarketDataSnapshot | None:
        """Fetch equity data via yfinance."""
        if not yf:
            return None

        try:
            asset = yf.Ticker(ticker)
            info = asset.fast_info
            if hasattr(info, "last_price") and info.last_price:
                return MarketDataSnapshot(
                    ticker=ticker,
                    price=float(info.last_price),
                    currency=info.currency if hasattr(info, "currency") else "USD",
                    source="yfinance",
                )
        except Exception as e:
            print(f"yfinance equity error for {ticker}: {e}")

        return None

    async def fetch_macro_data(self) -> dict[str, Any]:
        """Fetches macro data asynchronously."""
        return await asyncio.to_thread(self._fetch_macro_sync)

    def _fetch_macro_sync(self) -> dict[str, Any]:
        if obb is None:
            return {}

        data: dict[str, Any] = {}
        try:
            # CPI
            try:
                cpi = obb.economy.cpi(country="united_states").to_df()
                if not cpi.empty:
                    data["cpi_latest"] = float(cpi.iloc[-1].get("value") or 0.0)
            except Exception:
                pass

            # GDP
            try:
                gdp = obb.economy.gdp(country="united_states").to_df()
                if not gdp.empty:
                    data["gdp_latest"] = float(gdp.iloc[-1].get("value") or 0.0)
            except Exception:
                pass

            # Treasury
            try:
                rates = obb.fixedincome.government.treasury_rates().to_df()
                if not rates.empty and "10y" in rates.columns:
                    data["treasury_10y"] = float(rates.iloc[-1]["10y"])
            except Exception:
                pass

        except Exception as e:
            print(f"Macro fetch error: {e}")

        return data
