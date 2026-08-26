"""Market and macro data clients used by Scout."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any, ClassVar

from vestry.infrastructure.clients.openbb_macro import fetch_openbb_macro_payload
from vestry.logging import get_logger

from .models import MarketDataSnapshot

logger = get_logger(__name__)

try:
    import yfinance as yf  # type: ignore
except Exception:
    yf = None

try:
    from openbb import obb  # type: ignore
except ImportError:
    obb = None


class AsyncMarketDataClient:
    """
    Async wrapper around OpenBB and yfinance.
    Uses asyncio.to_thread for blocking calls.
    Supports: Equities, FX pairs, and single currencies.
    """

    # Common currency codes
    CURRENCY_CODES: ClassVar[set[str]] = {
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
            # The async/timeout wrapper around this synchronous path lives in
            # _fetch_ticker_data.
            # But since _fetch_sync is running in a thread, we can't await here easily
            # without redesigning.
            # Ideally, _fetch_sync should just call sync methods.
            # The timeout for OpenBB was causing the 30s hang.

            # Attempt OpenBB with a strict timeout? OpenBB calls are sync.
            # We rely on the wrapper to handle overall timeouts if we wanted,
            # or we skip OpenBB if it's known to be slow/broken for FX.

            # Prefer yfinance for FX; it is the reliable free provider here.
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
        # Single currency vs USD (e.g., "JPY" -> "USDJPY").
        symbol = f"USD{pair}" if len(pair) == 3 else pair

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
                # Only log for non-credential errors
                if "credential" not in str(e).lower():
                    logger.debug(
                        "scout_openbb_fx_error",
                        provider=provider,
                        symbol=symbol,
                        error=str(e),
                        error_type=type(e).__name__,
                    )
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
            logger.debug(
                "scout_yfinance_fx_error",
                yf_ticker=yf_ticker,
                error=str(e),
                error_type=type(e).__name__,
            )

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
                # Try to get change_percent from various possible column names
                change_percent = (
                    row.get("change_percent")
                    or row.get("regularMarketChangePercent")
                    or row.get("percent_change")
                )
                if price > 0:
                    return MarketDataSnapshot(
                        ticker=ticker,
                        price=price,
                        currency=str(row.get("currency", "USD")),
                        pe_ratio=float(row.get("pe_ratio") or row.get("pe") or 0.0)
                        or None,
                        change_percent=float(change_percent)
                        if change_percent is not None
                        else None,
                        source="openbb",
                    )
        except Exception as e:
            logger.debug(
                "scout_openbb_equity_error",
                ticker=ticker,
                error=str(e),
                error_type=type(e).__name__,
            )

        return None

    def _fetch_equity_yfinance(self, ticker: str) -> MarketDataSnapshot | None:
        """Fetch equity data via yfinance."""
        if not yf:
            return None

        try:
            asset = yf.Ticker(ticker)
            # Use full info for change_percent, fall back to fast_info for price
            full_info = asset.info
            price = full_info.get("regularMarketPrice") or full_info.get(
                "previousClose"
            )
            currency = full_info.get("currency")
            change_percent = full_info.get("regularMarketChangePercent")

            if not price:
                # Fallback to fast_info
                fast = asset.fast_info
                if hasattr(fast, "last_price") and fast.last_price:
                    price = float(fast.last_price)
                    currency = fast.currency if hasattr(fast, "currency") else "USD"

            if price:
                return MarketDataSnapshot(
                    ticker=ticker,
                    price=float(price),
                    currency=currency,
                    change_percent=float(change_percent)
                    if change_percent is not None
                    else None,
                    source="yfinance",
                )
        except Exception as e:
            logger.debug(
                "scout_yfinance_equity_error",
                ticker=ticker,
                error=str(e),
                error_type=type(e).__name__,
            )

        return None

    async def fetch_macro_data(self) -> dict[str, Any]:
        """Fetches macro data asynchronously."""
        return await asyncio.to_thread(self._fetch_macro_sync)

    def _fetch_macro_sync(self) -> dict[str, Any]:
        if obb is None:
            return {}
        return fetch_openbb_macro_payload(obb)
