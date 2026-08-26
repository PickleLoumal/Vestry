"""Scout market and macro data agent.

Web retrieval is owned by the orchestrator's evidence-bearing ``web_search`` tool.
Scout deliberately has no search client, model synthesizer, or social-search
mode; it only coordinates typed market and macro data reads.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

from langfuse import observe

from vestry.logging import get_logger
from vestry.orchestrator.models import ScoutDirectives
from vestry.utils.tracing import get_tracer, trace_span

from .models import IntelligencePayload, MarketDataSnapshot, Signal

if TYPE_CHECKING:
    from .sources import AsyncMarketDataClient

logger = get_logger(__name__)
tracer = get_tracer(__name__)
MAX_METADATA_ITEMS = 6

ScoutEventCallback = Callable[
    [
        Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
        str,
        Literal["init", "memory", "tools", "synthesis", "complete"],
        dict[str, Any] | None,
    ],
    None,
]


class ScoutAgent:
    """Fetch market quotes and macro indicators without performing web search."""

    def __init__(self) -> None:
        self._market: AsyncMarketDataClient | None = None

    @property
    def market(self) -> AsyncMarketDataClient:
        if self._market is None:
            from .sources import AsyncMarketDataClient

            self._market = AsyncMarketDataClient()
        return self._market

    @market.setter
    def market(self, value: AsyncMarketDataClient) -> None:
        self._market = value

    async def close(self) -> None:
        """Scout's market clients do not own persistent connections."""

    @observe(name="scout_execute")
    async def execute(
        self,
        directives: ScoutDirectives,
        on_event: ScoutEventCallback | None = None,
    ) -> IntelligencePayload:
        """Execute only the market and macro reads explicitly requested."""
        total_start = time.time()
        async with trace_span(
            "scout.execute",
            tracer,
            {
                "scout.tickers_count": len(directives.target_tickers),
                "scout.fetch_macro": directives.fetch_macro,
            },
        ):
            tasks: list[Any] = []
            task_names: list[str] = []
            if directives.target_tickers:
                if on_event:
                    tickers, total = self._limit_metadata_list(
                        directives.target_tickers
                    )
                    on_event(
                        "scout",
                        "Fetching ticker prices",
                        "tools",
                        {"tickers": tickers, "tickers_total": total},
                    )
                tasks.append(
                    self._timed_market_snapshot(
                        directives.target_tickers,
                        on_event=on_event,
                    )
                )
                task_names.append("market")
            if directives.fetch_macro:
                if on_event:
                    on_event("scout", "Fetching macro indicators", "tools", None)
                tasks.append(self._timed_macro_fetch(on_event=on_event))
                task_names.append("macro")

            if not tasks:
                return self._payload(
                    directives=directives,
                    market_data={},
                    macro_data={},
                    source="scout:market:empty",
                )

            results = await asyncio.gather(*tasks, return_exceptions=True)
            market_data: dict[str, MarketDataSnapshot] = {}
            macro_data: dict[str, Any] = {}
            for name, result in zip(task_names, results, strict=True):
                if isinstance(result, Exception):
                    logger.warning(
                        "scout_data_task_failed",
                        task=name,
                        error=str(result),
                        error_type=type(result).__name__,
                    )
                    continue
                if name == "market":
                    market_data = result
                else:
                    macro_data = result

            payload = self._payload(
                directives=directives,
                market_data=market_data,
                macro_data=macro_data,
                source="scout:market",
            )
            if on_event:
                on_event(
                    "scout",
                    "Market intelligence gathering complete",
                    "complete",
                    {"duration_ms": int((time.time() - total_start) * 1000)},
                )
            return payload

    async def _timed_market_snapshot(
        self,
        tickers: list[str],
        *,
        on_event: ScoutEventCallback | None,
    ) -> dict[str, MarketDataSnapshot]:
        start = time.time()
        result = await self.market.snapshot(tickers)
        if on_event:
            visible, total = self._limit_metadata_list(list(result))
            on_event(
                "scout",
                f"Fetched {len(result)} ticker prices",
                "tools",
                {
                    "tickers": visible,
                    "tickers_total": total,
                    "ticker_values": self._build_ticker_value_items(result, visible),
                    "data_sources": self._extract_market_sources(result),
                    "duration_ms": int((time.time() - start) * 1000),
                },
            )
        return result

    async def _timed_macro_fetch(
        self,
        *,
        on_event: ScoutEventCallback | None,
    ) -> dict[str, Any]:
        start = time.time()
        result = await self.market.fetch_macro_data()
        if on_event:
            indicators, total = self._limit_metadata_list(list(result))
            on_event(
                "scout",
                f"Fetched {len(result)} macro indicators",
                "tools",
                {
                    "indicators": indicators,
                    "indicators_total": total,
                    "indicator_values": self._build_indicator_value_items(
                        result,
                        indicators,
                    ),
                    "data_sources": ["openbb"] if total else [],
                    "duration_ms": int((time.time() - start) * 1000),
                },
            )
        return result

    def _payload(
        self,
        *,
        directives: ScoutDirectives,
        market_data: dict[str, MarketDataSnapshot],
        macro_data: dict[str, Any],
        source: str,
    ) -> IntelligencePayload:
        return IntelligencePayload(
            source=source,
            timestamp=datetime.now(timezone.utc).isoformat(),
            summary=self._build_summary(market_data, macro_data),
            signals=self._extract_market_signals(market_data),
            requested_tickers=directives.target_tickers,
            requested_macro=directives.fetch_macro,
            market_data=market_data,
            macro_data=macro_data,
        )

    @staticmethod
    def _build_summary(
        market_data: dict[str, MarketDataSnapshot],
        macro_data: dict[str, Any],
    ) -> str:
        parts: list[str] = []
        if market_data:
            rows = [
                f"{ticker}: {data.price} {data.currency}"
                for ticker, data in market_data.items()
            ]
            parts.append("Market data: " + ", ".join(rows))
        if macro_data:
            parts.append("Macro indicators: " + ", ".join(macro_data))
        return " | ".join(parts) if parts else "No market data requested."

    @staticmethod
    def _extract_market_signals(
        market_data: dict[str, MarketDataSnapshot],
    ) -> list[Signal]:
        signals: list[Signal] = []
        for ticker, data in market_data.items():
            change = data.change_percent or 0
            if abs(change) <= 5:
                continue
            signals.append(
                Signal(
                    type="risk" if change < 0 else "opportunity",
                    level="high" if abs(change) > 10 else "medium",
                    description=f"{ticker} moved {change:+.2f}% today",
                )
            )
        return signals

    @staticmethod
    def _limit_metadata_list(items: Sequence[str]) -> tuple[list[str], int]:
        cleaned = list(dict.fromkeys(item.strip() for item in items if item.strip()))
        return cleaned[:MAX_METADATA_ITEMS], len(cleaned)

    @staticmethod
    def _extract_market_sources(
        market_data: dict[str, MarketDataSnapshot],
    ) -> list[str]:
        return list(
            dict.fromkeys(item.source for item in market_data.values() if item.source)
        )

    @staticmethod
    def _build_ticker_value_items(
        market_data: dict[str, MarketDataSnapshot],
        tickers: Sequence[str],
    ) -> list[dict[str, Any]]:
        return [
            {
                "ticker": ticker,
                "price": market_data[ticker].price,
                "currency": market_data[ticker].currency,
                "change_percent": market_data[ticker].change_percent,
                "source": market_data[ticker].source,
            }
            for ticker in tickers
            if ticker in market_data
        ]

    @staticmethod
    def _build_indicator_value_items(
        macro_data: dict[str, Any],
        indicators: Sequence[str],
    ) -> list[dict[str, Any]]:
        return [
            {"indicator": indicator, "value": macro_data[indicator]}
            for indicator in indicators
            if isinstance(macro_data.get(indicator), (int, float, str))
            and not isinstance(macro_data.get(indicator), bool)
        ]
