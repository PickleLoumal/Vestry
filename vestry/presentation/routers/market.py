"""
Market Data Router.

Provides real-time market data endpoints using yfinance.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from anyio import CapacityLimiter, to_process

from vestry.presentation.dependencies import get_current_user

router = APIRouter(
    prefix="/market",
    tags=["Market Data"],
    dependencies=[Depends(get_current_user)],
)

# Header quote fan-out shares yfinance's global HTTP/cookie machinery. Bound
# this optional workload so dated Ledger FX reads keep provider capacity.
_QUOTE_LIMITER = CapacityLimiter(2)
MAX_QUOTE_BATCH_SIZE = 12
MAX_MARKET_SYMBOL_LENGTH = 20
MAX_MARKET_LABEL_LENGTH = 60
_ALLOWED_MARKET_SYMBOL_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.-=^_"
)


# --- Response Schemas ---


class MarketQuote(BaseModel):
    """Single market quote."""

    model_config = ConfigDict(strict=True)

    symbol: str
    label: str
    price: float | None = None
    change_percent: float | None = None
    trend: str = "neutral"
    error: str | None = None


class MarketDataResponse(BaseModel):
    """Market data response containing multiple quotes."""

    model_config = ConfigDict(strict=True)

    indices: list[MarketQuote]
    fx_rates: list[MarketQuote]
    crypto: list[MarketQuote]
    timestamp: str


def _normalize_market_symbol(symbol: str) -> str:
    normalized = str(symbol or "").strip()
    if (
        not normalized
        or len(normalized) > MAX_MARKET_SYMBOL_LENGTH
        or any(ch not in _ALLOWED_MARKET_SYMBOL_CHARS for ch in normalized)
    ):
        raise HTTPException(status_code=422, detail="Invalid market symbol")
    return normalized


def _normalize_market_label(label: str, *, fallback: str) -> str:
    normalized = str(label or "").strip() or fallback
    return normalized[:MAX_MARKET_LABEL_LENGTH]


def _normalize_quote_items(symbols: list[dict[str, str]]) -> list[dict[str, str]]:
    if len(symbols) > MAX_QUOTE_BATCH_SIZE:
        raise HTTPException(
            status_code=422,
            detail=f"Too many symbols; maximum is {MAX_QUOTE_BATCH_SIZE}",
        )

    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in symbols:
        symbol = _normalize_market_symbol(item.get("symbol", ""))
        if symbol in seen:
            continue
        seen.add(symbol)
        normalized.append(
            {
                "symbol": symbol,
                "label": _normalize_market_label(
                    item.get("label", symbol),
                    fallback=symbol,
                ),
            }
        )
    if not normalized:
        raise HTTPException(status_code=422, detail="At least one symbol is required")
    return normalized


# --- Default Symbols Configuration ---

DEFAULT_FX_PAIRS = [
    {"symbol": "HKD=X", "label": "USD/HKD"},
    {"symbol": "CNYHKD=X", "label": "CNY/HKD"},
    {"symbol": "EURHKD=X", "label": "EUR/HKD"},
]

DEFAULT_INDICES = [
    {"symbol": "^GSPC", "label": "S&P 500"},
    {"symbol": "^VIX", "label": "VIX Index"},
    {"symbol": "GC=F", "label": "GOLD"},
    {"symbol": "CL=F", "label": "CRUDE OIL"},
]

DEFAULT_CRYPTO = [
    {"symbol": "BTC-USD", "label": "BTC/USD"},
    {"symbol": "ETH-USD", "label": "ETH/USD"},
    {"symbol": "SOL-USD", "label": "SOL/USD"},
]


# --- Helper Functions ---


def _fetch_quote_sync(symbol: str, label: str) -> MarketQuote:
    """Fetch a single quote synchronously (for thread pool)."""
    import yfinance as yf

    try:
        ticker = yf.Ticker(symbol)
        info = ticker.info

        price = info.get("regularMarketPrice") or info.get("previousClose")
        change_percent = info.get("regularMarketChangePercent")

        if change_percent is None:
            # Calculate from previous close
            prev_close = info.get("previousClose")
            if prev_close and price:
                change_percent = ((price - prev_close) / prev_close) * 100

        trend = "up" if (change_percent or 0) >= 0 else "down"

        return MarketQuote(
            symbol=symbol,
            label=label,
            price=float(price) if price else None,
            change_percent=float(change_percent) if change_percent else None,
            trend=trend,
        )
    except Exception as e:
        return MarketQuote(
            symbol=symbol,
            label=label,
            error=str(e),
        )


async def _fetch_quote(symbol: str, label: str) -> MarketQuote:
    """Isolate provider imports and CPU work from local reads and execution."""
    return await to_process.run_sync(
        _fetch_quote_sync, symbol, label, cancellable=True, limiter=_QUOTE_LIMITER
    )


# --- Routes ---


@router.get("/dashboard", response_model=MarketDataResponse)
async def get_dashboard_market_data() -> MarketDataResponse:
    """
    Get market data for the dashboard header.

    Returns real-time quotes for:
    - FX rates (USD/HKD, CNY/HKD)
    - Major indices (S&P 500, VIX)
    - Crypto (BTC/USD, ETH/USD)

    Uses yfinance for data fetching with parallel requests.
    """
    from datetime import datetime, timezone

    # Fetch all quotes in parallel
    tasks = []

    for item in DEFAULT_FX_PAIRS:
        tasks.append(_fetch_quote(item["symbol"], item["label"]))

    for item in DEFAULT_INDICES:
        tasks.append(_fetch_quote(item["symbol"], item["label"]))

    for item in DEFAULT_CRYPTO:
        tasks.append(_fetch_quote(item["symbol"], item["label"]))

    results = await asyncio.gather(*tasks)

    # Split results back into categories
    fx_count = len(DEFAULT_FX_PAIRS)
    idx_count = len(DEFAULT_INDICES)

    fx_rates = list(results[:fx_count])
    indices = list(results[fx_count : fx_count + idx_count])
    crypto = list(results[fx_count + idx_count :])

    return MarketDataResponse(
        fx_rates=fx_rates,
        indices=indices,
        crypto=crypto,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@router.get("/quote/{symbol}", response_model=MarketQuote)
async def get_single_quote(symbol: str) -> MarketQuote:
    """
    Get a single market quote.

    Args:
        symbol: Ticker symbol (e.g., "AAPL", "BTC-USD", "HKD=X")

    Returns:
        MarketQuote with price and change data.
    """
    symbol = _normalize_market_symbol(symbol)
    result = await _fetch_quote(symbol, symbol)

    if result.error:
        raise HTTPException(
            status_code=404,
            detail=f"Failed to fetch {symbol}: {result.error}",
        )

    return result


@router.post("/quotes", response_model=list[MarketQuote])
async def get_multiple_quotes(symbols: list[dict[str, str]]) -> list[MarketQuote]:
    """
    Get quotes for multiple symbols.

    Args:
        symbols: List of {"symbol": "...", "label": "..."} objects.

    Returns:
        List of MarketQuote objects.
    """
    items = _normalize_quote_items(symbols)
    tasks = [_fetch_quote(item["symbol"], item["label"]) for item in items]
    return list(await asyncio.gather(*tasks))
