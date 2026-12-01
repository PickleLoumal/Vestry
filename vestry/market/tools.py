"""Typed producer functions for canonical provider-backed market reads."""

from __future__ import annotations

import dataclasses
from datetime import date
from typing import Any, Protocol

from pydantic import BaseModel

from vestry.domain.health import DataHealthReport
from vestry.market.models import DatedFxRate, FxRateSnapshot


class MarketDataProvider(Protocol):
    async def get_fx_pair_rate(
        self,
        base_currency: str,
        quote_currency: str,
    ) -> FxRateSnapshot: ...

    async def get_historical_fx_pair_rates(
        self,
        base_currency: str,
        quote_currency: str,
        *,
        as_of_dates: tuple[date, ...],
        max_lookback_days: int = 7,
    ) -> dict[date, DatedFxRate]: ...

    async def get_macro_indicators(self) -> BaseModel | dict[str, Any]: ...

    async def get_quote_history(
        self,
        *,
        tickers: list[str],
        period: str,
    ) -> dict[str, Any]: ...


MAX_MARKET_HISTORICAL_TICKERS = 10
_ALLOWED_MARKET_SYMBOL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-=^_")
_ALLOWED_MARKET_PERIODS = frozenset({"1mo", "3mo", "6mo", "1y", "2y", "5y", "10y"})


def _normalize_market_tickers(tickers: list[str]) -> list[str]:
    if not isinstance(tickers, list):
        raise ValueError("tickers must be a list")

    normalized: list[str] = []
    seen: set[str] = set()
    for raw in tickers:
        symbol = str(raw or "").strip().upper()
        if not symbol:
            continue
        if len(symbol) > 20 or any(
            character not in _ALLOWED_MARKET_SYMBOL_CHARS for character in symbol
        ):
            raise ValueError(f"Invalid ticker symbol: {symbol!r}")
        if symbol not in seen:
            normalized.append(symbol)
            seen.add(symbol)

    if not normalized:
        raise ValueError("At least one ticker is required")
    if len(normalized) > MAX_MARKET_HISTORICAL_TICKERS:
        raise ValueError(
            f"Too many tickers; maximum is {MAX_MARKET_HISTORICAL_TICKERS}"
        )
    return normalized


def _normalize_market_period(period: str) -> str:
    normalized = str(period or "").strip().lower()
    if normalized not in _ALLOWED_MARKET_PERIODS:
        raise ValueError(
            "Unsupported period; use one of "
            + ", ".join(sorted(_ALLOWED_MARKET_PERIODS))
        )
    return normalized


def _required_currency(value: object, *, context: str) -> str:
    currency = str(value or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise RuntimeError(f"{context} currency must be a three-letter code")
    return currency


def _health_payload(health: DataHealthReport) -> dict[str, Any]:
    return dataclasses.asdict(health)


def _provider_payload(
    value: BaseModel | dict[str, Any],
    *,
    source: str,
) -> dict[str, Any]:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return dict(value)
    raise TypeError(f"{source} provider must return a typed object")


async def market_fx_rates(
    provider: MarketDataProvider,
    *,
    base_currency: str,
    quote_currency: str,
) -> dict[str, Any]:
    base = _required_currency(base_currency, context="FX base")
    quote = _required_currency(quote_currency, context="FX quote")
    snapshot = await provider.get_fx_pair_rate(base, quote)
    if (snapshot.base_currency, snapshot.quote_currency) != (base, quote):
        raise ValueError("FX provider returned a different currency pair")
    health = (
        DataHealthReport.healthy(sources=[snapshot.source])
        if snapshot.availability == "available"
        else DataHealthReport.unavailable(failed_sources=[snapshot.source])
    )
    return {**snapshot.model_dump(mode="json"), "health": _health_payload(health)}


async def market_macro_indicators(
    provider: MarketDataProvider,
    *,
    as_of: str,
    reporting_currency: str,
) -> dict[str, Any]:
    date.fromisoformat(as_of)
    result = _provider_payload(
        await provider.get_macro_indicators(),
        source="macro indicator",
    )
    observations = result.get("observations")
    observations = observations if isinstance(observations, list) else []
    observed_metrics = {
        str(item.get("metric_id")) for item in observations if isinstance(item, dict)
    }
    source = str(result.get("source") or "unavailable")
    if len(observed_metrics) == 3:
        health = DataHealthReport.healthy(sources=[source])
    elif observed_metrics:
        health = DataHealthReport.partial(
            available=[source],
            failed=["macro_indicator_provider"],
            missing_types=[
                metric_id
                for metric_id in (
                    "inflation_rate",
                    "risk_free_rate",
                    "gdp_growth",
                )
                if metric_id not in observed_metrics
            ],
        )
    else:
        health = DataHealthReport.unavailable(
            failed_sources=["macro_indicator_provider"]
        )
    result["reporting_currency"] = _required_currency(
        reporting_currency,
        context="ledger reporting",
    )
    result["health"] = _health_payload(health)
    return result


async def market_quote_history(
    provider: MarketDataProvider,
    *,
    tickers: list[str],
    period: str = "3mo",
) -> dict[str, Any]:
    canonical_tickers = _normalize_market_tickers(tickers)
    canonical_period = _normalize_market_period(period)
    result = _provider_payload(
        await provider.get_quote_history(
            tickers=canonical_tickers,
            period=canonical_period,
        ),
        source="market quote history",
    )
    availability = str(result.get("availability") or "unavailable")
    source = str(result.get("source") or "unavailable")
    if availability == "available":
        health = DataHealthReport.healthy(sources=[source])
    elif availability == "partial":
        requested = result.get("requested_tickers") or []
        observed = set(result.get("market_data") or {})
        health = DataHealthReport.partial(
            available=[source],
            failed=["quote_provider"],
            missing_types=[
                str(ticker) for ticker in requested if ticker not in observed
            ],
        )
    else:
        health = DataHealthReport.unavailable(failed_sources=["quote_provider"])
    result["health"] = _health_payload(health)
    return result


__all__ = [
    "MAX_MARKET_HISTORICAL_TICKERS",
    "MarketDataProvider",
    "market_fx_rates",
    "market_macro_indicators",
    "market_quote_history",
]
