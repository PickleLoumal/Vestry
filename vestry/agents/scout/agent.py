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
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Protocol

from langfuse import observe

from vestry.config import settings
from vestry.logging import get_logger
from vestry.orchestrator.models import ScoutDirectives
from vestry.utils.tracing import get_tracer, trace_span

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

logger = get_logger(__name__)
tracer = get_tracer(__name__)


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
        
        async with trace_span(
            "scout.execute",
            tracer,
            {
                "scout.should_search": directives.should_search,
                "scout.tickers_count": len(directives.target_tickers),
                "scout.fetch_macro": directives.fetch_macro,
            },
        ) as span:
            logger.info(
                "scout_execute_start",
                should_search=directives.should_search,
                tickers=directives.target_tickers,
                tickers_count=len(directives.target_tickers),
                fetch_macro=directives.fetch_macro,
                use_agentic_mode=getattr(directives, "use_agentic_mode", False),
            )

            # Check for agentic mode - delegate to execute_agentic
            use_agentic_mode = getattr(directives, "use_agentic_mode", False)
            if use_agentic_mode and settings.xai_api_key:
                logger.info(
                    "scout_execute_delegate_to_agentic",
                    reason="use_agentic_mode=True",
                )
                return await self.execute_agentic(directives)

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
                logger.info("scout_execute_early_return", reason="no_external_data_needed")
                if span:
                    from vestry.utils.tracing import set_span_attribute
                    set_span_attribute(span, "scout.early_return", True)
                return self._create_empty_payload(directives)

            # Prepare coroutines based on directives
            tasks = []
            task_names = []

            # 1. Web Search (conditional) - now with X search support
            if directives.should_search and directives.search_topic:
                # Determine if we should use combined web+X search
                if use_x_search and settings.xai_x_search_enabled and settings.xai_api_key:
                    logger.debug(
                        "scout_execute_search_mode",
                        mode="web_x_combined",
                        topic_preview=directives.search_topic[:50],
                    )
                    tasks.append(
                        self._timed_social_search(
                            directives.search_topic, x_search_focus
                        )
                    )
                    task_names.append("social_search")
                else:
                    logger.debug(
                        "scout_execute_search_mode",
                        mode="web_only",
                        topic_preview=directives.search_topic[:50],
                    )
                    tasks.append(self._timed_search(directives.search_topic))
                    task_names.append("search")
            elif use_x_search and x_search_focus and settings.xai_x_search_enabled:
                # X-only search when search_topic is empty but x_search_focus is set
                logger.debug(
                    "scout_execute_search_mode",
                    mode="x_only",
                    focus_preview=x_search_focus[:50],
                )
                tasks.append(self._timed_social_search(x_search_focus, x_search_focus))
                task_names.append("x_search")
            else:
                tasks.append(self._empty_list())
                task_names.append("search_skip")

            # 2. Market Data (conditional)
            if directives.target_tickers:
                logger.debug(
                    "scout_execute_market_fetch",
                    tickers=directives.target_tickers,
                    tickers_count=len(directives.target_tickers),
                )
                tasks.append(self._timed_market_snapshot(directives.target_tickers))
                task_names.append("market")
            else:
                tasks.append(self._empty_dict())
                task_names.append("market_skip")

            # 3. Macro Data (conditional)
            if directives.fetch_macro:
                logger.debug("scout_execute_macro_fetch")
                tasks.append(self._timed_macro_fetch())
                task_names.append("macro")
            else:
                tasks.append(self._empty_dict())
                task_names.append("macro_skip")

            # Execute in parallel
            parallel_start = time.time()
            logger.debug("scout_execute_parallel_start", tasks=task_names)
            results = await asyncio.gather(*tasks, return_exceptions=True)
            parallel_time = time.time() - parallel_start
            logger.debug(
                "scout_execute_parallel_complete",
                duration_ms=int(parallel_time * 1000),
            )

            # Unpack results with error handling
            search_results = self._safe_unpack(results[0], [])
            market_data = self._safe_unpack(results[1], {})
            macro_data = self._safe_unpack(results[2], {})

            # Log what was fetched
            logger.info(
                "scout_execute_results",
                search_results_count=len(search_results),
                market_tickers_count=len(market_data),
                macro_keys_count=len(macro_data),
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
                logger.debug("scout_execute_synthesis_start", search_results_count=len(search_results))
                payload = await self.synthesizer.synthesize(
                    task=task,
                    intent=intent,
                    search_results=search_results,
                    market_data=market_data,
                    macro_data=macro_data,
                    memory_context=[],
                )
                synth_time = time.time() - synth_start
                logger.debug(
                    "scout_execute_synthesis_complete",
                    duration_ms=int(synth_time * 1000),
                )
            else:
                # Build payload directly without LLM synthesis
                logger.debug("scout_execute_synthesis_skipped", reason="no_search_results")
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
            if span:
                from vestry.utils.tracing import set_span_attribute
                set_span_attribute(span, "scout.search_results_count", len(search_results))
                set_span_attribute(span, "scout.market_tickers_count", len(market_data))
                set_span_attribute(span, "scout.macro_keys_count", len(macro_data))
                set_span_attribute(span, "scout.duration_ms", int(total_time * 1000))
            
            logger.info(
                "scout_execute_complete",
                total_ms=int(total_time * 1000),
                search_results_count=len(search_results),
                market_tickers_count=len(market_data),
                macro_keys_count=len(macro_data),
            )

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
        logger.debug("scout_search_start", provider=provider_name, topic_preview=topic[:50])

        try:
            result = await self.web_search.search([topic], depth="basic")

            # If x.ai returns empty, try DuckDuckGo fallback
            if not result and settings.xai_api_key:
                logger.debug("scout_search_xai_empty", attempting_fallback="duckduckgo")
                if self._ddg_client is None:
                    self._ddg_client = DuckDuckGoSearchClient()
                result = await self._ddg_client.search([topic], depth="basic")

            search_time = time.time() - start
            logger.info(
                "scout_search_complete",
                provider=provider_name,
                duration_ms=int(search_time * 1000),
                results_count=len(result),
            )
            return result

        except Exception as e:
            logger.warning(
                "scout_search_primary_failed",
                provider=provider_name,
                error=str(e),
                error_type=type(e).__name__,
                attempting_fallback="duckduckgo",
            )

            # Fallback to DuckDuckGo
            try:
                if self._ddg_client is None:
                    self._ddg_client = DuckDuckGoSearchClient()
                result = await self._ddg_client.search([topic], depth="basic")
                fallback_time = time.time() - start
                logger.info(
                    "scout_search_fallback_succeeded",
                    provider="duckduckgo",
                    duration_ms=int(fallback_time * 1000),
                    results_count=len(result),
                )
                return result
            except Exception as ddg_error:
                total_time = time.time() - start
                logger.error(
                    "scout_search_all_failed",
                    primary_provider=provider_name,
                    fallback_provider="duckduckgo",
                    primary_error=str(e),
                    fallback_error=str(ddg_error),
                    duration_ms=int(total_time * 1000),
                )
                raise

    async def _timed_social_search(self, topic: str, x_focus: str = "") -> list:
        """
        Combined web + X/Twitter search with timing.

        Uses x.ai agent with both web_search and x_search tools enabled.
        Falls back to regular web search if X search is unavailable.
        """
        start = time.time()
        logger.debug("scout_social_search_start", topic_preview=topic[:50], x_focus_preview=x_focus[:50] if x_focus else "")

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

            social_time = time.time() - start
            logger.info(
                "scout_social_search_complete",
                duration_ms=int(social_time * 1000),
                results_count=len(result),
            )
            return result

        except Exception as e:
            logger.warning(
                "scout_social_search_failed",
                error=str(e),
                error_type=type(e).__name__,
                attempting_fallback="web_only",
            )

            # Fall back to regular web search
            try:
                result = await self._timed_search(topic)
                return result
            except Exception as fallback_error:
                logger.error(
                    "scout_social_search_fallback_failed",
                    social_error=str(e),
                    fallback_error=str(fallback_error),
                )
                raise

    async def _timed_market_snapshot(self, tickers: list[str]) -> dict:
        """Market snapshot with timing."""
        start = time.time()
        logger.debug("scout_market_snapshot_start", tickers=tickers, tickers_count=len(tickers))
        try:
            result = await self.market.snapshot(tickers)
            market_time = time.time() - start
            logger.info(
                "scout_market_snapshot_complete",
                duration_ms=int(market_time * 1000),
                tickers_count=len(result),
            )
            return result
        except Exception as e:
            market_time = time.time() - start
            logger.error(
                "scout_market_snapshot_failed",
                error=str(e),
                error_type=type(e).__name__,
                duration_ms=int(market_time * 1000),
                tickers_count=len(tickers),
            )
            raise

    async def _timed_macro_fetch(self) -> dict:
        """Macro data fetch with timing."""
        start = time.time()
        logger.debug("scout_macro_fetch_start")
        try:
            result = await self.market.fetch_macro_data()
            macro_time = time.time() - start
            logger.info(
                "scout_macro_fetch_complete",
                duration_ms=int(macro_time * 1000),
                keys_count=len(result),
            )
            return result
        except Exception as e:
            macro_time = time.time() - start
            logger.error(
                "scout_macro_fetch_failed",
                error=str(e),
                error_type=type(e).__name__,
                duration_ms=int(macro_time * 1000),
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
                "scout_task_failed",
                error=str(result),
                error_type=type(result).__name__,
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

        logger.info(
            "scout_execute_agentic_start",
            max_turns=max_turns,
            topic=directives.search_topic[:100] if directives.search_topic else "(empty)",
        )

        # Validate prerequisites
        if not settings.xai_api_key:
            logger.warning("scout_execute_agentic_no_key", reason="XAI_API_KEY_not_configured")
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

        logger.debug(
            "scout_execute_agentic_config",
            query_preview=query[:100],
            tools=tools,
            max_turns=max_turns,
        )

        # Progress wrapper
        def progress_wrapper(progress: AgentProgress):
            logger.debug(
                "scout_execute_agentic_progress",
                turn=progress.turn,
                tool_calls_count=len(progress.tool_calls),
                reasoning_tokens=progress.reasoning_tokens,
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

            logger.info(
                "scout_execute_agentic_complete",
                turns_used=result.turns_used,
                tool_calls_count=len(result.tool_calls),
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
            
            # Phase 4: Extract price for affordability queries
            extracted_price = None
            price_breakdown = None
            if self._is_affordability_query(query):
                extracted_price, price_breakdown = self._extract_price_from_content(
                    result.content, query
                )
                if extracted_price:
                    logger.info(
                        "scout_agentic_price_extracted",
                        price=extracted_price,
                        has_breakdown=bool(price_breakdown),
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
                extracted_price=extracted_price,
                price_breakdown=price_breakdown,
            )

            total_time = time.time() - total_start
            logger.info(
                "scout_execute_agentic_complete",
                total_ms=int(total_time * 1000),
                turns_used=result.turns_used,
                tool_calls_count=len(result.tool_calls),
                citations_total=citation_meta.total_count,
                citations_web=citation_meta.web_count,
                citations_x=citation_meta.x_count,
            )

            return payload

        except Exception as e:
            total_time = time.time() - total_start
            logger.exception(
                "scout_execute_agentic_failed",
                error=str(e),
                error_type=type(e).__name__,
                total_ms=int(total_time * 1000),
            )

            # Fall back to regular execute
            logger.info("scout_execute_agentic_fallback", reason="falling_back_to_regular_execute")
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

    def _is_affordability_query(self, query: str) -> bool:
        """Check if query is about affordability/pricing."""
        query_lower = query.lower()
        affordability_keywords = [
            "afford", "buy", "purchase", "cost", "price", "budget",
            "trip", "travel", "vacation", "holiday", "flight", "hotel",
            "how much", "expensive", "cheap",
        ]
        return any(kw in query_lower for kw in affordability_keywords)

    def _extract_price_from_content(
        self, content: str, query: str
    ) -> tuple[float | None, dict[str, float] | None]:
        """
        Extract total price and breakdown from agentic search content.
        
        Uses multiple regex patterns to find prices in various formats and currencies.
        Returns (total_price_hkd, price_breakdown) or (None, None) if not found.
        """
        import re
        
        if not content:
            return None, None
        
        # FX rates for conversion to HKD
        fx_rates = {
            "USD": 7.8, "US$": 7.8, "US $": 7.8,
            "HKD": 1.0, "HK$": 1.0, "HK $": 1.0,
            "EUR": 8.5, "€": 8.5,
            "GBP": 10.0, "£": 10.0,
            "CNY": 1.1, "RMB": 1.1,
            "JPY": 0.052,
        }
        
        prices_found = []
        breakdown = {}
        total_prices = []  # Prices explicitly marked as "total"
        
        # Multiple patterns for better coverage
        patterns = [
            # Pattern 1: Currency symbol before number: $1,234 or $ 1,234
            r'(?:US\s*\$|HK\s*\$|\$|€|£)\s*([\d,]+(?:\.\d{1,2})?)',
            # Pattern 2: Number followed by currency word: 1234 USD, 1,234 dollars
            r'([\d,]+(?:\.\d{1,2})?)\s*(?:USD|HKD|EUR|GBP|dollars?)',
            # Pattern 3: Ranges like $3,000-$5,000 or $3,000 to $5,000 (capture both ends)
            r'\$\s*([\d,]+(?:\.\d{1,2})?)\s*(?:-|to)\s*\$?\s*([\d,]+(?:\.\d{1,2})?)',
        ]
        
        def get_fx_rate(context: str) -> float:
            """Determine FX rate from surrounding context."""
            context_upper = context.upper()
            if "HK$" in context or "HKD" in context_upper:
                return 1.0
            if "€" in context or "EUR" in context_upper:
                return 8.5
            if "£" in context or "GBP" in context_upper:
                return 10.0
            if "¥" in context:
                # Distinguish JPY vs CNY by context
                if "yen" in context.lower() or "japan" in context.lower():
                    return 0.052
                return 1.1  # Default to CNY
            # Default to USD
            return 7.8
        
        def categorize_price(context_lower: str, hkd_amount: float):
            """Categorize price by context and add to breakdown."""
            if any(k in context_lower for k in ["total", "budget", "overall", "grand total", "all-in"]):
                total_prices.append(hkd_amount)
            elif any(k in context_lower for k in ["flight", "airfare", "airline", "air ticket"]):
                breakdown["flights"] = breakdown.get("flights", 0) + hkd_amount
            elif any(k in context_lower for k in ["hotel", "accommodation", "lodging", "stay", "night"]):
                breakdown["hotels"] = breakdown.get("hotels", 0) + hkd_amount
            elif any(k in context_lower for k in ["food", "meal", "dining", "restaurant", "eat"]):
                breakdown["meals"] = breakdown.get("meals", 0) + hkd_amount
            elif any(k in context_lower for k in ["transport", "taxi", "uber", "subway", "metro"]):
                breakdown["transport"] = breakdown.get("transport", 0) + hkd_amount
            elif any(k in context_lower for k in ["activity", "attraction", "ticket", "tour", "museum"]):
                breakdown["activities"] = breakdown.get("activities", 0) + hkd_amount
            else:
                prices_found.append(hkd_amount)
        
        # Extract prices using all patterns
        for pattern in patterns:
            for match in re.finditer(pattern, content, re.IGNORECASE):
                groups = match.groups()
                context = content[max(0, match.start()-50):min(len(content), match.end()+50)]
                context_lower = context.lower()
                rate = get_fx_rate(context)
                
                # Handle range patterns (pattern 3)
                if len(groups) == 2 and groups[1]:
                    try:
                        low = float(groups[0].replace(',', ''))
                        high = float(groups[1].replace(',', ''))
                        # Use midpoint for ranges
                        amount = (low + high) / 2
                        hkd_amount = amount * rate
                        categorize_price(context_lower, hkd_amount)
                    except ValueError:
                        pass
                else:
                    # Single price
                    amount_str = groups[0]
                    if amount_str:
                        try:
                            amount = float(amount_str.replace(',', ''))
                            # Skip very small amounts (likely per-unit prices)
                            if amount < 10:
                                continue
                            hkd_amount = amount * rate
                            categorize_price(context_lower, hkd_amount)
                        except ValueError:
                            pass
        
        # Calculate total
        if total_prices:
            # Use explicitly marked total prices
            total = max(total_prices)
        elif breakdown:
            # Sum up categorized expenses
            total = sum(breakdown.values())
        elif prices_found:
            # Fall back to largest price found
            total = max(prices_found)
        else:
            return None, None
        
        # Sanity check: reasonable travel budget range (HKD 1,000 - 5,000,000)
        if 1000 <= total <= 5000000:
            logger.info(
                "scout_price_extraction_success",
                total_hkd=total,
                breakdown=breakdown,
                prices_found_count=len(prices_found),
                total_prices_count=len(total_prices),
            )
            return total, breakdown if breakdown else None
        
        logger.debug(
            "scout_price_extraction_sanity_failed",
            total=total,
            reason="outside_range",
        )
        return None, None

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
