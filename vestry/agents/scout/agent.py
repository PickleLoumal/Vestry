"""
ScoutAgent (v2.0 - Hardened): The Disciplined Falcon.

Implements directive-based execution with strict cost controls.
- Strict Early Return: No API calls if not needed
- Ticker Trust: Uses provided tickers directly
- Planning logic moved to Orchestrator
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from langfuse import observe
from vestry.orchestrator.models import ScoutDirectives

from .cache import TTLCache
from .llm import AsyncLLMClient, IntelligenceSynthesizer
from .memory import ScoutMemory
from .models import (
    IntelligencePayload,
    MarketDataSnapshot,
    ScoutIntent,
    ScoutTask,
    Signal,
)
from .sources import AsyncMarketDataClient, AsyncTavilyClient

logger = logging.getLogger(__name__)


class ScoutAgent:
    """
    Scout Agent (v2.0): Directive-driven intelligence gathering.

    Key changes from v1:
    - execute() method accepts ScoutDirectives from Orchestrator
    - Strict early return when should_search=False
    - No internal intent parsing (delegated to Orchestrator)
    """

    def __init__(self, cache_ttl_seconds: int = 3600):
        self.cache = TTLCache(ttl_seconds=cache_ttl_seconds)
        self.memory = ScoutMemory()
        self.web_search = AsyncTavilyClient()
        self.market = AsyncMarketDataClient()
        self.synthesizer = IntelligenceSynthesizer(AsyncLLMClient())

    async def close(self):
        """Clean up resources."""
        await self.web_search.close()
        await self.synthesizer.llm.close()

    @observe(name="scout_execute")
    async def execute(self, directives: ScoutDirectives) -> IntelligencePayload:
        """
        Execute intelligence gathering based on Orchestrator directives.

        Args:
            directives: Structured directives from Orchestrator

        Returns:
            IntelligencePayload with gathered intelligence

        COST CONTROL:
        - should_search=False -> NO Tavily API call (saves ~$0.01 per call)
        - fetch_macro=False -> NO macro data fetch
        - Empty target_tickers -> NO market data fetch
        """
        total_start = time.time()
        print(
            f"[Scout] 🔍 execute() START: search={directives.should_search}, tickers={directives.target_tickers}"
        )
        logger.info(
            f"ScoutAgent executing: search={directives.should_search}, tickers={len(directives.target_tickers)}"
        )

        # STRICT EARLY RETURN: If nothing to do, return empty payload
        if (
            not directives.should_search
            and not directives.target_tickers
            and not directives.fetch_macro
        ):
            print("[Scout] ⚡ EARLY RETURN: No external data needed")
            logger.info("ScoutAgent: No external data needed, returning empty payload")
            return self._create_empty_payload(directives)

        # Prepare coroutines based on directives
        tasks = []
        task_names = []

        # 1. Web Search (conditional)
        if directives.should_search and directives.search_topic:
            print(f"[Scout]   📡 Will search: '{directives.search_topic[:50]}...'")
            tasks.append(self._timed_search(directives.search_topic))
            task_names.append("search")
        else:
            tasks.append(self._empty_list())
            task_names.append("search_skip")

        # 2. Market Data (conditional)
        if directives.target_tickers:
            print(f"[Scout]   📊 Will fetch market: {directives.target_tickers}")
            tasks.append(self._timed_market_snapshot(directives.target_tickers))
            task_names.append("market")
        else:
            tasks.append(self._empty_dict())
            task_names.append("market_skip")

        # 3. Macro Data (conditional)
        if directives.fetch_macro:
            print("[Scout]   🌍 Will fetch macro data")
            tasks.append(self._timed_macro_fetch())
            task_names.append("macro")
        else:
            tasks.append(self._empty_dict())
            task_names.append("macro_skip")

        # Execute in parallel
        parallel_start = time.time()
        print(f"[Scout]   ⏳ Starting parallel tasks: {task_names}")
        results = await asyncio.gather(*tasks, return_exceptions=True)
        print(
            f"[Scout]   ✓ Parallel tasks complete ({time.time() - parallel_start:.2f}s)"
        )

        # Unpack results with error handling
        search_results = self._safe_unpack(results[0], [])
        market_data = self._safe_unpack(results[1], {})
        macro_data = self._safe_unpack(results[2], {})

        # Log what was fetched
        print(
            f"[Scout]   Results: search={len(search_results)}, market={len(market_data)}, macro={len(macro_data)}"
        )
        logger.info(
            f"ScoutAgent results: {len(search_results)} search, {len(market_data)} market, {len(macro_data)} macro"
        )

        # Build payload
        # Create a minimal ScoutIntent for compatibility
        intent = ScoutIntent(
            intent_type="general",
            search_queries=[directives.search_topic] if directives.search_topic else [],
            tickers=directives.target_tickers,
            requires_macro=directives.fetch_macro,
        )

        # Create task for synthesis
        task = ScoutTask(
            query=directives.search_topic or "Directive-based intelligence gathering",
            context=[f"ticker:{t}" for t in directives.target_tickers],
            depth="shallow",
        )

        # Only synthesize if we have search results (otherwise skip LLM call)
        if search_results:
            synth_start = time.time()
            print("[Scout]   🧠 Starting LLM synthesis (search results found)...")
            payload = await self.synthesizer.synthesize(
                task=task,
                intent=intent,
                search_results=search_results,
                market_data=market_data,
                macro_data=macro_data,
                memory_context=[],
            )
            print(
                f"[Scout]   ✓ LLM synthesis complete ({time.time() - synth_start:.2f}s)"
            )
        else:
            # Build payload directly without LLM synthesis
            print("[Scout]   ⚡ Skipping LLM synthesis (no search results)")
            payload = IntelligencePayload(
                source="scout:directive",
                timestamp=datetime.now(timezone.utc).isoformat(),
                query=task.query,
                intent=intent,
                summary=self._build_summary(market_data, macro_data),
                signals=self._extract_market_signals(market_data),
                market_data=market_data,
                macro_data=macro_data,
                source_urls=[],
            )

        payload.timestamp = datetime.now(timezone.utc).isoformat()

        total_time = time.time() - total_start
        print(f"[Scout] ✅ execute() COMPLETE ({total_time:.2f}s)")

        return payload

    async def _timed_search(self, topic: str) -> list:
        """Web search with timing."""
        start = time.time()
        print("[Scout]     🌐 Web search starting...")
        try:
            result = await self.web_search.search([topic], depth="shallow")
            print(
                f"[Scout]     ✓ Web search done ({time.time() - start:.2f}s) - {len(result)} results"
            )
            return result
        except Exception as e:
            print(f"[Scout]     ❌ Web search failed ({time.time() - start:.2f}s): {e}")
            raise

    async def _timed_market_snapshot(self, tickers: list[str]) -> dict:
        """Market snapshot with timing."""
        start = time.time()
        print(f"[Scout]     📈 Market snapshot starting for {tickers}...")
        try:
            result = await self.market.snapshot(tickers)
            print(
                f"[Scout]     ✓ Market snapshot done ({time.time() - start:.2f}s) - {len(result)} tickers"
            )
            return result
        except Exception as e:
            print(
                f"[Scout]     ❌ Market snapshot failed ({time.time() - start:.2f}s): {e}"
            )
            raise

    async def _timed_macro_fetch(self) -> dict:
        """Macro data fetch with timing."""
        start = time.time()
        print("[Scout]     🌍 Macro fetch starting...")
        try:
            result = await self.market.fetch_macro_data()
            print(f"[Scout]     ✓ Macro fetch done ({time.time() - start:.2f}s)")
            return result
        except Exception as e:
            print(
                f"[Scout]     ❌ Macro fetch failed ({time.time() - start:.2f}s): {e}"
            )
            raise

    def _create_empty_payload(self, directives: ScoutDirectives) -> IntelligencePayload:
        """Create an empty payload when no external data is needed."""
        return IntelligencePayload(
            source="scout:directive:empty",
            timestamp=datetime.now(timezone.utc).isoformat(),
            query="No external data requested",
            intent=ScoutIntent(
                intent_type="general",
                search_queries=[],
                tickers=[],
                requires_macro=False,
            ),
            summary="No external intelligence was requested for this query.",
            signals=[],
            market_data={},
            macro_data={},
            source_urls=[],
        )

    def _build_summary(
        self, market_data: dict[str, MarketDataSnapshot], macro_data: dict[str, Any]
    ) -> str:
        """Build a simple summary from market and macro data."""
        parts = []

        if market_data:
            ticker_summaries = []
            for ticker, data in market_data.items():
                if isinstance(data, MarketDataSnapshot):
                    change = (
                        f" ({data.change_percent:+.2f}%)" if data.change_percent else ""
                    )
                    ticker_summaries.append(
                        f"{ticker}: {data.price} {data.currency}{change}"
                    )
                elif isinstance(data, dict):
                    price = data.get("price", "N/A")
                    currency = data.get("currency", "")
                    ticker_summaries.append(f"{ticker}: {price} {currency}")
            if ticker_summaries:
                parts.append("Market Data: " + ", ".join(ticker_summaries))

        if macro_data:
            parts.append(f"Macro indicators: {', '.join(macro_data.keys())}")

        return " | ".join(parts) if parts else "No external data available."

    def _extract_market_signals(
        self, market_data: dict[str, MarketDataSnapshot]
    ) -> list[Signal]:
        """Extract simple signals from market data."""
        signals = []

        for ticker, data in market_data.items():
            if isinstance(data, MarketDataSnapshot):
                change = data.change_percent or 0
                if abs(change) > 5:
                    level = "high" if abs(change) > 10 else "medium"
                    signal_type = "risk" if change < 0 else "opportunity"
                    signals.append(
                        Signal(
                            type=signal_type,
                            level=level,
                            description=f"{ticker} moved {change:+.2f}% today",
                            citation=None,
                        )
                    )

        return signals

    def _safe_unpack(self, result: Any, default: Any) -> Any:
        """Safely unpack a result, returning default if it's an exception."""
        if isinstance(result, Exception):
            logger.warning(
                f"ScoutAgent: Task failed with {type(result).__name__}: {result}"
            )
            return default
        return result

    async def _empty_list(self) -> list:
        """Return empty list (for skipped search)."""
        return []

    async def _empty_dict(self) -> dict:
        """Return empty dict (for skipped market/macro)."""
        return {}

    # =====================================================
    # Legacy Methods (preserved for backward compatibility)
    # =====================================================

    async def gather(
        self, task: ScoutTask | None = None, portfolio: list[str] | None = None
    ) -> IntelligencePayload:
        """
        Legacy orchestration pipeline.
        Flow: Input -> Normalize -> Cache -> RAG -> Plan -> Execute -> Synthesize -> Memorize -> Output

        DEPRECATED: Use execute(directives) for new code.
        """
        # 1. Normalize Input
        normalized_task = self._normalize_task(task, portfolio)
        cache_key = normalized_task.cache_key()

        # 2. Cache Check (Short-term)
        cached_data = self.cache.get(cache_key)
        if cached_data:
            return IntelligencePayload.model_validate(cached_data)

        # 3. Retrieve Long-term Memory (RAG)
        memory_context = self.memory.query(normalized_task.query, n_results=3)

        # 4. Intent Planning (legacy - internal to Scout)
        intent = await self.synthesizer.plan(normalized_task, memory_context)

        # 5. Async Execution (Parallel)
        search_coro = self.web_search.search(
            intent.search_queries, depth=normalized_task.depth
        )

        all_tickers = list(
            set(
                intent.tickers
                + self._extract_tickers(portfolio, normalized_task.context)
            )
        )
        market_coro = self.market.snapshot(all_tickers)

        macro_coro = (
            self.market.fetch_macro_data()
            if intent.requires_macro
            else self._empty_macro()
        )

        web_results, market_data, macro_data = await asyncio.gather(
            search_coro, market_coro, macro_coro
        )

        # 6. Synthesis
        payload = await self.synthesizer.synthesize(
            task=normalized_task,
            intent=intent,
            search_results=web_results,
            market_data=market_data,
            macro_data=macro_data,
            memory_context=memory_context,
        )

        payload.timestamp = datetime.now(timezone.utc).isoformat()

        # 7. Memorize (Long-term Storage)
        self._memorize_insights(payload, intent)

        # 8. Cache Set
        self.cache.set(cache_key, payload.model_dump())

        return payload

    def _memorize_insights(self, payload: IntelligencePayload, intent: Any):
        """Stores summary and critical signals to long-term memory."""
        if not payload.summary or len(payload.summary) < 10:
            return

        important_signals = [
            s for s in payload.signals if s.level in ("medium", "high")
        ]

        content_parts = [
            f"Date: {payload.timestamp}",
            f"Query: {payload.query}",
            f"Summary: {payload.summary}",
        ]
        if important_signals:
            content_parts.append("Signals:")
            for s in important_signals:
                content_parts.append(f"- [{s.type.upper()}] {s.description}")

        full_content = "\n".join(content_parts)

        self.memory.add(
            full_content,
            meta={
                "source": "scout_report",
                "query": payload.query,
                "intent_type": intent.intent_type,
                "has_signals": len(important_signals) > 0,
            },
        )

    async def _empty_macro(self) -> dict[str, Any]:
        return {}

    def _normalize_task(
        self, task: ScoutTask | None, portfolio: list[str] | None
    ) -> ScoutTask:
        if task:
            return task

        query = "Latest macro and portfolio intelligence"
        context = [f"portfolio:{ticker}" for ticker in portfolio or []]
        return ScoutTask(query=query, context=context, depth="shallow")

    def _extract_tickers(
        self, portfolio: Sequence[str] | None, context: list[str]
    ) -> list[str]:
        tickers: list[str] = []
        if portfolio:
            tickers.extend([t.strip() for t in portfolio if t])

        for item in context:
            if item.lower().startswith("ticker:") or item.lower().startswith(
                "portfolio:"
            ):
                try:
                    tickers.append(item.split(":", 1)[1].strip())
                except IndexError:
                    pass

        return list(set(t for t in tickers if t))
