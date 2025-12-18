"""
ScoutAgent (v2.2 - x.ai Native): The Disciplined Falcon.

Implements directive-based execution with strict cost controls.
- Strict Early Return: No API calls if not needed
- Ticker Trust: Uses provided tickers directly
- Planning logic moved to Orchestrator
- x.ai Agent Tools integration for all search operations

Search Provider:
- x.ai Agent Tools (primary - requires XAI_API_KEY)
- DuckDuckGo (free fallback when x.ai unavailable)
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Protocol

from langfuse import observe

from vestry.config import settings
from vestry.orchestrator.models import ScoutDirectives

from .cache import TTLCache
from .llm import AsyncLLMClient, IntelligenceSynthesizer
from .memory import ScoutMemory
from .models import (
    IntelligencePayload,
    MarketDataSnapshot,
    ScoutIntent,
    ScoutTask,
    SearchResult,
    Signal,
)
from .sources import AsyncMarketDataClient, DuckDuckGoSearchClient, XAISearchClient

if TYPE_CHECKING:
    from typing import Literal

    from vestry.domain.interfaces.clients import AgentSearchResultDTO

logger = logging.getLogger(__name__)


class SearchClientProtocol(Protocol):
    """Protocol for search clients used by ScoutAgent."""

    async def search(
        self,
        queries: list[str],
        depth: str = "basic",
    ) -> list[SearchResult]:
        ...

    async def close(self) -> None:
        ...


class ScoutAgent:
    """
    Scout Agent (v2.2): Directive-driven intelligence gathering.

    Key changes from v2.1:
    - x.ai Agent Tools is the primary search provider
    - Dependency injection for search client
    - Support for X/Twitter search via x_search() tool
    - DuckDuckGo as free fallback when x.ai unavailable
    """

    def __init__(
        self,
        cache_ttl_seconds: int = 3600,
        search_client: SearchClientProtocol | None = None,
    ):
        """
        Initialize Scout Agent.

        Args:
            cache_ttl_seconds: TTL for intelligence cache.
            search_client: Optional search client for DI. If None, uses
                           default search factory based on settings.
        """
        self.cache = TTLCache(ttl_seconds=cache_ttl_seconds)
        self.memory = ScoutMemory()
        self.market = AsyncMarketDataClient()
        self.synthesizer = IntelligenceSynthesizer(AsyncLLMClient())

        # Initialize search clients based on settings or use injected client
        self._search_client = search_client
        self._xai_client: XAISearchClient | None = None
        self._ddg_client: DuckDuckGoSearchClient | None = None

    @property
    def web_search(self) -> SearchClientProtocol:
        """
        Get the primary search client.

        Returns appropriate search client based on configuration:
        1. Injected client (if provided via DI)
        2. x.ai client (if xai_api_key configured)
        3. DuckDuckGo client (free fallback)
        """
        if self._search_client is not None:
            return self._search_client

        # Check if x.ai is configured
        if settings.xai_api_key:
            if self._xai_client is None:
                self._xai_client = XAISearchClient()
                logger.info("ScoutAgent: Using x.ai Agent Tools for search")
            return self._xai_client

        # Fall back to DuckDuckGo (free)
        if self._ddg_client is None:
            self._ddg_client = DuckDuckGoSearchClient()
            logger.info("ScoutAgent: Using DuckDuckGo for search (no XAI_API_KEY)")
        return self._ddg_client

    async def close(self):
        """Clean up resources."""
        # Close search clients
        if self._xai_client:
            await self._xai_client.close()
        if self._ddg_client:
            await self._ddg_client.close()
        if self._search_client:
            await self._search_client.close()

        # Close synthesizer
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
        - should_search=False -> NO search API call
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

        # Check for X search intent
        use_x_search = getattr(directives, "use_x_search", False)
        x_search_focus = getattr(directives, "x_search_focus", "")

        # STRICT EARLY RETURN: If nothing to do, return empty payload
        if (
            not directives.should_search
            and not directives.target_tickers
            and not directives.fetch_macro
            and not use_x_search
        ):
            print("[Scout] ⚡ EARLY RETURN: No external data needed")
            logger.info("ScoutAgent: No external data needed, returning empty payload")
            return self._create_empty_payload(directives)

        # Prepare coroutines based on directives
        tasks = []
        task_names = []

        # 1. Web Search (conditional) - now with X search support
        if directives.should_search and directives.search_topic:
            # Determine if we should use combined web+X search
            if use_x_search and settings.xai_x_search_enabled and settings.xai_api_key:
                print(
                    f"[Scout]   📡 Will search (web+X): '{directives.search_topic[:50]}...'"
                )
                tasks.append(
                    self._timed_social_search(
                        directives.search_topic, x_search_focus
                    )
                )
                task_names.append("social_search")
            else:
                print(f"[Scout]   📡 Will search: '{directives.search_topic[:50]}...'")
                tasks.append(self._timed_search(directives.search_topic))
                task_names.append("search")
        elif use_x_search and x_search_focus and settings.xai_x_search_enabled:
            # X-only search when search_topic is empty but x_search_focus is set
            print(f"[Scout]   📱 Will X-search: '{x_search_focus[:50]}...'")
            tasks.append(self._timed_social_search(x_search_focus, x_search_focus))
            task_names.append("x_search")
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
        """
        Web search with timing and fallback to DuckDuckGo.

        Fallback priority:
        1. x.ai Agent Tools (if configured)
        2. DuckDuckGo (free fallback)
        """
        start = time.time()
        provider_name = "x.ai" if settings.xai_api_key else "DuckDuckGo"
        print(f"[Scout]     🌐 Web search starting ({provider_name})...")

        try:
            result = await self.web_search.search([topic], depth="basic")

            # If x.ai returns empty, try DuckDuckGo fallback
            if not result and settings.xai_api_key:
                print("[Scout]     ⚠️ x.ai returned empty, trying DuckDuckGo fallback...")
                if self._ddg_client is None:
                    self._ddg_client = DuckDuckGoSearchClient()
                result = await self._ddg_client.search([topic], depth="basic")

            print(
                f"[Scout]     ✓ Web search done ({time.time() - start:.2f}s) - {len(result)} results"
            )
            return result

        except Exception as e:
            print(f"[Scout]     ⚠️ Primary search failed: {e}")
            logger.warning(f"Primary search failed: {e}, attempting DuckDuckGo fallback")

            # Fallback to DuckDuckGo
            try:
                print("[Scout]     🔄 Trying DuckDuckGo fallback...")
                if self._ddg_client is None:
                    self._ddg_client = DuckDuckGoSearchClient()
                result = await self._ddg_client.search([topic], depth="basic")
                print(
                    f"[Scout]     ✓ DuckDuckGo fallback succeeded ({time.time() - start:.2f}s)"
                )
                return result
            except Exception as ddg_error:
                print(f"[Scout]     ⚠️ DuckDuckGo fallback failed: {ddg_error}")
                logger.warning(f"DuckDuckGo fallback failed: {ddg_error}")

            print(f"[Scout]     ❌ All search providers failed ({time.time() - start:.2f}s)")
            raise

    async def _timed_social_search(self, topic: str, x_focus: str = "") -> list:
        """
        Combined web + X/Twitter search with timing.

        Uses x.ai agent with both web_search and x_search tools enabled.
        Falls back to regular web search if X search is unavailable.
        """
        start = time.time()
        print(f"[Scout]     🌐+📱 Social search starting (web + X)...")

        # Ensure XAI client is available
        if self._xai_client is None:
            self._xai_client = XAISearchClient()

        try:
            # Build combined query with X focus
            query = topic
            if x_focus and x_focus != topic:
                query = f"{topic} (X/Twitter focus: {x_focus})"

            # Use search_with_social for combined results
            result = await self._xai_client.search_with_social(
                queries=[query],
                include_x=True,
                depth="basic",
            )

            print(
                f"[Scout]     ✓ Social search done ({time.time() - start:.2f}s) - {len(result)} results"
            )
            return result

        except Exception as e:
            print(f"[Scout]     ⚠️ Social search failed: {e}")
            logger.warning(f"Social search failed: {e}, falling back to web-only")

            # Fall back to regular web search
            try:
                result = await self._timed_search(topic)
                return result
            except Exception as fallback_error:
                print(f"[Scout]     ❌ Fallback web search also failed: {fallback_error}")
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

    def _safe_unpack[T](self, result: T | Exception, default: T) -> T:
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
    # Phase 4: Agentic Execution Mode
    # =====================================================

    @observe(name="scout_execute_agentic")
    async def execute_agentic(
        self,
        directives: ScoutDirectives,
        on_progress: Callable[[str], None] | None = None,
    ) -> IntelligencePayload:
        """
        Execute full agentic research task using x.ai Agent Tools.

        This is the most powerful mode, allowing the agent to autonomously
        research complex financial questions using multiple tool calls across
        multiple turns.

        Args:
            directives: Structured directives from Orchestrator with use_agentic_mode=True.
            on_progress: Optional callback for progress updates.

        Returns:
            IntelligencePayload with comprehensive research results.

        COST NOTE: Agentic mode can use significantly more tokens and make
        multiple tool calls. Use with caution and set appropriate max_turns.
        """
        from vestry.infrastructure.clients.xai_agent import AgentProgress, XAIAgentClient
        from vestry.utils.citations import (
            citations_to_dict,
            get_citation_metadata,
            parse_inline_citations,
        )

        total_start = time.time()
        max_turns = getattr(directives, "max_turns", settings.xai_max_turns)

        print(f"[Scout] 🤖 execute_agentic() START (max_turns={max_turns})")
        logger.info(
            f"ScoutAgent agentic execution: topic={directives.search_topic[:50] if directives.search_topic else 'N/A'}"
        )

        # Validate prerequisites
        if not settings.xai_api_key:
            logger.warning("Agentic mode requested but XAI_API_KEY not configured")
            return self._create_empty_payload(directives)

        # Initialize x.ai agent client
        agent = XAIAgentClient()

        # Build tools list based on directives
        tools = ["web_search"]
        if getattr(directives, "use_x_search", False) and settings.xai_x_search_enabled:
            tools.append("x_search")

        # Build query
        query = directives.search_topic or "Comprehensive financial intelligence analysis"
        x_focus = getattr(directives, "x_search_focus", "")
        if x_focus:
            query = f"{query} (X/Twitter focus: {x_focus})"

        print(f"[Scout]   🔍 Query: '{query[:80]}...'")
        print(f"[Scout]   🔧 Tools: {tools}")

        # Progress wrapper
        def progress_wrapper(progress: AgentProgress):
            print(
                f"[Scout]     Turn {progress.turn}: "
                f"{len(progress.tool_calls)} tool calls, "
                f"{progress.reasoning_tokens} reasoning tokens"
            )
            if on_progress:
                on_progress(progress)

        try:
            # Execute agentic task
            result = await agent.execute_agentic(
                query=query,
                tools=tools,
                max_turns=max_turns,
                enable_citations=settings.xai_inline_citations_enabled,
                on_progress=progress_wrapper,
            )

            print(
                f"[Scout]   ✓ Agentic execution complete: "
                f"{result.turns_used} turns, {len(result.tool_calls)} tool calls"
            )

            # Parse citations
            _, parsed_citations = parse_inline_citations(
                result.content,
                result.inline_citations,
            )
            citation_meta = get_citation_metadata(parsed_citations)

            # Build signals from citations
            signals = self._extract_signals_from_agentic(result, parsed_citations)

            # Build intent
            intent = ScoutIntent(
                intent_type="general",
                search_queries=[query],
                tickers=directives.target_tickers,
                requires_macro=directives.fetch_macro,
            )

            # Create payload
            payload = IntelligencePayload(
                source="scout:xai_agentic",
                timestamp=datetime.now(timezone.utc).isoformat(),
                query=query,
                intent=intent,
                summary=result.content,
                signals=signals,
                market_data={},  # TODO: Could add market data fetch in parallel
                macro_data={},
                source_urls=result.citations,
                structured_citations=citations_to_dict(parsed_citations),
            )

            total_time = time.time() - total_start
            print(f"[Scout] ✅ execute_agentic() COMPLETE ({total_time:.2f}s)")
            print(
                f"[Scout]   📊 Stats: {citation_meta.total_count} citations "
                f"({citation_meta.web_count} web, {citation_meta.x_count} X)"
            )

            return payload

        except Exception as e:
            total_time = time.time() - total_start
            print(f"[Scout] ❌ Agentic execution failed ({total_time:.2f}s): {e}")
            logger.error(f"Agentic execution failed: {e}")

            # Fall back to regular execute
            logger.info("Falling back to regular execute()")
            return await self.execute(directives)

        finally:
            await agent.close()

    def _extract_signals_from_agentic(
        self, result: "AgentSearchResultDTO", citations: list[str]
    ) -> list[Signal]:
        """Extract signals from agentic execution result."""
        signals = []

        # Create a high-level signal about the research quality
        if result.turns_used > 1:
            signals.append(
                Signal(
                    type="info",
                    level="medium",
                    description=f"Deep research completed: {result.turns_used} turns, {len(result.citations)} sources",
                    citation=result.citations[0] if result.citations else None,
                )
            )

        # Create signals from citation sources
        for i, citation in enumerate(citations[:5]):  # Top 5 citations
            source_type = getattr(citation, "source_type", "web")
            url = getattr(citation, "url", "")

            if source_type == "x":
                signals.append(
                    Signal(
                        type="info",
                        level="low",
                        description=f"Social insight from X/Twitter",
                        citation=url,
                        citation_url=url,
                        citation_type="x",
                        citation_id=str(i + 1),
                    )
                )

        return signals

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

    def _memorize_insights(self, payload: IntelligencePayload, intent: ScoutIntent) -> None:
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
