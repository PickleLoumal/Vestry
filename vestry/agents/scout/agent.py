"""
ScoutAgent: The "Falcon" of Vestry.
Implements Intent Parsing, Async Parallel Execution, Strong Schemas, and Long-term Memory (RAG).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence

from .cache import TTLCache
from .llm import IntelligenceSynthesizer, AsyncLLMClient
from .models import ScoutTask, IntelligencePayload
from .sources import AsyncMarketDataClient, AsyncTavilyClient
from .memory import ScoutMemory, MemoryItem


class ScoutAgent:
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

    async def gather(self, task: ScoutTask | None = None, portfolio: List[str] | None = None) -> IntelligencePayload:
        """
        The main orchestration pipeline.
        Flow: Input -> Normalize -> Cache -> RAG -> Plan -> Execute -> Synthesize -> Memorize -> Output
        """
        # 1. Normalize Input
        normalized_task = self._normalize_task(task, portfolio)
        cache_key = normalized_task.cache_key()

        # 2. Cache Check (Short-term)
        cached_data = self.cache.get(cache_key)
        if cached_data:
            return IntelligencePayload.model_validate(cached_data)

        # 3. Retrieve Long-term Memory (RAG)
        # Fetch relevant historical context (e.g. previous findings on this topic)
        memory_context = self.memory.query(normalized_task.query, n_results=3)

        # 4. Intent Planning
        intent = await self.synthesizer.plan(normalized_task, memory_context)
        
        # 5. Async Execution (Parallel)
        search_coro = self.web_search.search(intent.search_queries, depth=normalized_task.depth)
        
        all_tickers = list(set(intent.tickers + self._extract_tickers(portfolio, normalized_task.context)))
        market_coro = self.market.snapshot(all_tickers)
        
        macro_coro = self.market.fetch_macro_data() if intent.requires_macro else self._empty_macro()

        web_results, market_data, macro_data = await asyncio.gather(
            search_coro, 
            market_coro, 
            macro_coro
        )

        # 6. Synthesis
        payload = await self.synthesizer.synthesize(
            task=normalized_task,
            intent=intent,
            search_results=web_results,
            market_data=market_data,
            macro_data=macro_data,
            memory_context=memory_context
        )
        
        payload.timestamp = datetime.now(timezone.utc).isoformat()

        # 7. Memorize (Long-term Storage)
        # Store high-value insights back into ChromaDB
        self._memorize_insights(payload, intent)

        # 8. Cache Set
        self.cache.set(cache_key, payload.model_dump())

        return payload

    def _memorize_insights(self, payload: IntelligencePayload, intent: Any):
        """Stores summary and critical signals to long-term memory."""
        # Only store if there's substance
        if not payload.summary or len(payload.summary) < 10:
            return

        # Filter for medium/high importance
        important_signals = [s for s in payload.signals if s.level in ("medium", "high")]
        
        content_parts = [
            f"Date: {payload.timestamp}",
            f"Query: {payload.query}",
            f"Summary: {payload.summary}"
        ]
        if important_signals:
            content_parts.append("Signals:")
            for s in important_signals:
                content_parts.append(f"- [{s.type.upper()}] {s.description}")
        
        full_content = "\n".join(content_parts)
        
        self.memory.add(full_content, meta={
            "source": "scout_report",
            "query": payload.query,
            "intent_type": intent.intent_type,
            "has_signals": len(important_signals) > 0
        })

    async def _empty_macro(self) -> Dict[str, Any]:
        return {}

    def _normalize_task(self, task: ScoutTask | None, portfolio: List[str] | None) -> ScoutTask:
        if task:
            return task

        query = "Latest macro and portfolio intelligence"
        context = [f"portfolio:{ticker}" for ticker in portfolio or []]
        return ScoutTask(query=query, context=context, depth="shallow")

    def _extract_tickers(self, portfolio: Sequence[str] | None, context: List[str]) -> List[str]:
        tickers: List[str] = []
        if portfolio:
            tickers.extend([t.strip() for t in portfolio if t])

        for item in context:
            if item.lower().startswith("ticker:") or item.lower().startswith("portfolio:"):
                try:
                    tickers.append(item.split(":", 1)[1].strip())
                except IndexError:
                    pass

        return list(set(t for t in tickers if t))
