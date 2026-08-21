"""
ScoutAgent (v2.3 - Provider Native): The Disciplined Falcon.

Implements directive-based execution with strict cost controls.
- Strict Early Return: No API calls if not needed
- Ticker Trust: Uses provided tickers directly
- Planning logic moved to Orchestrator
- Provider-native search integration

Search Provider:
- Gemini Google Search grounding when LLM_PROVIDER=gemini
- x.ai Agent Tools when LLM_PROVIDER=xai
- DuckDuckGo free fallback when provider-native search is unavailable
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlparse

from langfuse import observe

from vestry.config import settings
from vestry.logging import get_logger
from vestry.orchestrator.models import ScoutDirectives
from vestry.runtime.provider_credentials import resolve_provider_api_key
from vestry.utils.tracing import get_tracer, trace_span

from .cache import TTLCache
from .llm import AsyncLLMClient, IntelligenceSynthesizer
from .models import (
    IntelligencePayload,
    MarketDataSnapshot,
    ScoutIntent,
    ScoutTask,
    SearchResult,
    Signal,
)

if TYPE_CHECKING:
    from typing import Literal

    from vestry.domain.interfaces.clients import AgentSearchResultDTO

    from .memory import ScoutMemory
    from .sources import (
        AsyncMarketDataClient,
        DuckDuckGoSearchClient,
        GeminiSearchClient,
        XAISearchClient,
    )

logger = get_logger(__name__)
tracer = get_tracer(__name__)
MAX_METADATA_ITEMS = 6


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
    Scout Agent (v2.3): Directive-driven intelligence gathering.

    Key changes from v2.1:
    - Search follows the active LLM provider
    - Dependency injection for search client
    - Support for X/Twitter search via x_search() tool
    - DuckDuckGo as free fallback when provider search is unavailable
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
        self._memory: ScoutMemory | None = None
        self._market: AsyncMarketDataClient | None = None
        # Client is rebuilt per synthesis from ModelSlot.SCOUT so actor
        # preferences apply even when this agent is a long-lived singleton.
        self.synthesizer = IntelligenceSynthesizer(AsyncLLMClient())

        # Initialize search clients based on settings or use injected client
        self._search_client = search_client
        self._gemini_client: GeminiSearchClient | None = None
        self._xai_client: XAISearchClient | None = None
        self._ddg_client: DuckDuckGoSearchClient | None = None

    @property
    def memory(self) -> ScoutMemory:
        if self._memory is None:
            from .memory import ScoutMemory

            self._memory = ScoutMemory()
        return self._memory

    @memory.setter
    def memory(self, value: ScoutMemory) -> None:
        self._memory = value

    @property
    def market(self) -> AsyncMarketDataClient:
        if self._market is None:
            from .sources import AsyncMarketDataClient

            self._market = AsyncMarketDataClient()
        return self._market

    @market.setter
    def market(self, value: AsyncMarketDataClient) -> None:
        self._market = value

    def _duckduckgo_client(self) -> DuckDuckGoSearchClient:
        if self._ddg_client is None:
            from .sources import DuckDuckGoSearchClient

            self._ddg_client = DuckDuckGoSearchClient()
        return self._ddg_client

    def _xai_search_client(self) -> XAISearchClient:
        if self._xai_client is None:
            from .sources import XAISearchClient

            self._xai_client = XAISearchClient()
        return self._xai_client

    @property
    def web_search(self) -> SearchClientProtocol:
        """
        Get the primary search client.

        Returns appropriate search client based on configuration:
        1. Injected client (if provided via DI)
        2. Provider-native client for LLM_PROVIDER
        3. DuckDuckGo client (free fallback)
        """
        if self._search_client is not None:
            return self._search_client

        if settings.llm_provider == "gemini" and resolve_provider_api_key(
            "gemini", deployment_fallback=settings.gemini_api_key
        ):
            if self._gemini_client is None:
                from .sources import GeminiSearchClient

                self._gemini_client = GeminiSearchClient()
                logger.info("ScoutAgent: Using Gemini Google Search grounding")
            return self._gemini_client

        if (
            settings.llm_provider == "xai"
            and settings.xai_search_enabled
            and resolve_provider_api_key(
                "xai", deployment_fallback=settings.xai_api_key or settings.grok_api_key
            )
        ):
            if self._xai_client is None:
                logger.info("ScoutAgent: Using x.ai Agent Tools for search")
            return self._xai_search_client()

        if self._ddg_client is None:
            logger.info(
                "ScoutAgent: Using DuckDuckGo for search",
                llm_provider=settings.llm_provider,
            )
        return self._duckduckgo_client()

    def _search_provider_name(self, client: SearchClientProtocol) -> str:
        provider_name = getattr(client, "provider_name", None)
        if isinstance(provider_name, str) and provider_name.strip():
            return provider_name
        if client is self._gemini_client:
            return "Gemini Google Search"
        if client is self._xai_client:
            return "x.ai"
        if client is self._ddg_client:
            return "DuckDuckGo"
        return "Injected search"

    async def close(self):
        """Clean up resources."""
        # Close search clients
        if self._gemini_client:
            await self._gemini_client.close()
        if self._xai_client:
            await self._xai_client.close()
        if self._ddg_client:
            await self._ddg_client.close()
        if self._search_client:
            await self._search_client.close()

        # Close synthesizer
        await self.synthesizer.llm.close()

    @observe(name="scout_execute")
    async def execute(
        self,
        directives: ScoutDirectives,
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> IntelligencePayload:
        """
        Execute intelligence gathering based on Orchestrator directives.

        Args:
            directives: Structured directives from Orchestrator
            on_event: Optional callback for streaming fine-grained events.
                      Signature: (agent, action, phase, metadata) -> None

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
            if (
                use_agentic_mode
                and settings.llm_provider == "xai"
                and resolve_provider_api_key(
                    "xai",
                    deployment_fallback=settings.xai_api_key or settings.grok_api_key,
                )
            ):
                logger.info(
                    "scout_execute_delegate_to_agentic",
                    reason="use_agentic_mode=True",
                )
                return await self.execute_agentic(directives, on_event=on_event)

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
                if (
                    use_x_search
                    and settings.xai_x_search_enabled
                    and resolve_provider_api_key(
                        "xai",
                        deployment_fallback=settings.xai_api_key or settings.grok_api_key,
                    )
                ):
                    logger.debug(
                        "scout_execute_search_mode",
                        mode="web_x_combined",
                        topic_preview=directives.search_topic[:50],
                    )
                    if on_event:
                        on_event(
                            "scout",
                            "Searching web + X",
                            "tools",
                            {"search_mode": "web_x"},
                        )
                    tasks.append(
                        self._timed_social_search(
                            directives.search_topic, x_search_focus, on_event
                        )
                    )
                    task_names.append("social_search")
                else:
                    logger.debug(
                        "scout_execute_search_mode",
                        mode="web_only",
                        topic_preview=directives.search_topic[:50],
                    )
                    if on_event:
                        on_event(
                            "scout",
                            "Searching the web",
                            "tools",
                            {"search_mode": "web_only"},
                        )
                    tasks.append(self._timed_search(directives.search_topic, on_event))
                    task_names.append("search")
            elif use_x_search and x_search_focus and settings.xai_x_search_enabled:
                # X-only search when search_topic is empty but x_search_focus is set
                logger.debug(
                    "scout_execute_search_mode",
                    mode="x_only",
                    focus_preview=x_search_focus[:50],
                )
                if on_event:
                    on_event(
                        "scout",
                        "Searching X/Twitter",
                        "tools",
                        {"search_mode": "x_only"},
                    )
                tasks.append(self._timed_social_search(x_search_focus, x_search_focus, on_event))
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
                if on_event:
                    tickers, tickers_total = self._limit_metadata_list(
                        directives.target_tickers
                    )
                    on_event(
                        "scout",
                        "Fetching ticker prices",
                        "tools",
                        {"tickers": tickers, "tickers_total": tickers_total},
                    )
                tasks.append(self._timed_market_snapshot(directives.target_tickers, on_event))
                task_names.append("market")
            else:
                tasks.append(self._empty_dict())
                task_names.append("market_skip")

            # 3. Macro Data (conditional)
            if directives.fetch_macro:
                logger.debug("scout_execute_macro_fetch")
                if on_event:
                    on_event("scout", "Fetching macro indicators", "tools", None)
                tasks.append(self._timed_macro_fetch(on_event))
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
                if on_event:
                    sources, sources_total = self._limit_metadata_list(
                        self._extract_domains(search_results)
                    )
                    on_event(
                        "scout",
                        f"Synthesizing {len(search_results)} sources",
                        "synthesis",
                        {"sources": sources, "sources_total": sources_total},
                    )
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

                # Fallback: regex price extraction when LLM didn't extract a price
                if (
                    payload.extracted_price is None
                    and self._is_affordability_query(task.query)
                    and search_results
                ):
                    combined_content = "\n".join(
                        r.content or "" for r in search_results
                    )
                    if payload.summary:
                        combined_content = payload.summary + "\n" + combined_content
                    fallback_price, fallback_breakdown = (
                        self._extract_price_from_content(combined_content, task.query)
                    )
                    if fallback_price is not None:
                        payload.extracted_price = fallback_price
                        payload.price_breakdown = (
                            fallback_breakdown or payload.price_breakdown
                        )
                        logger.info(
                            "scout_price_fallback_applied",
                            extracted_price=fallback_price,
                            breakdown_keys=list(fallback_breakdown)
                            if fallback_breakdown
                            else [],
                            source="regex",
                        )
                    else:
                        logger.warning(
                            "scout_price_fallback_failed",
                            query_preview=task.query[:80],
                            content_len=len(combined_content),
                        )

                if on_event:
                    on_event("scout", "Intelligence synthesis complete", "synthesis", {"duration_ms": int(synth_time * 1000)})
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

    async def _timed_search(
        self,
        topic: str,
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> list:
        """
        Web search with timing and fallback to DuckDuckGo.

        Fallback priority:
        1. Active LLM provider's native search (if configured)
        2. DuckDuckGo (free fallback)
        """
        start = time.time()
        primary_client = self.web_search
        provider_name = self._search_provider_name(primary_client)
        logger.debug("scout_search_start", provider=provider_name, topic_preview=topic[:50])
        
        if on_event:
            on_event(
                "scout",
                f"Querying {provider_name}",
                "tools",
                {"provider": provider_name},
            )

        try:
            result = await primary_client.search([topic], depth="basic")

            # If the provider-native search returns empty, try DuckDuckGo fallback.
            if not result and primary_client is not self._ddg_client:
                logger.debug(
                    "scout_search_provider_empty",
                    provider=provider_name,
                    attempting_fallback="duckduckgo",
                )
                if on_event:
                    on_event("scout", "Trying DuckDuckGo fallback", "tools", None)
                result = await self._duckduckgo_client().search(
                    [topic],
                    depth="basic",
                )

            search_time = time.time() - start
            logger.info(
                "scout_search_complete",
                provider=provider_name,
                duration_ms=int(search_time * 1000),
                results_count=len(result),
            )
            if on_event:
                sources, sources_total = self._limit_metadata_list(
                    self._extract_domains(result)
                )
                source_urls, source_urls_total = self._limit_metadata_list(
                    [entry.url for entry in result if isinstance(entry, SearchResult)]
                )
                metadata = {
                    "results": len(result),
                    "duration_ms": int(search_time * 1000),
                    "provider": provider_name,
                    "query": topic,
                    "sources": sources,
                    "sources_total": sources_total,
                }
                if source_urls:
                    metadata["source_urls"] = source_urls
                    metadata["source_urls_total"] = source_urls_total
                on_event(
                    "scout",
                    f"Found {len(result)} results from {sources_total} sources",
                    "tools",
                    metadata,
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
            if on_event:
                on_event("scout", f"{provider_name} failed, trying fallback", "tools", {"error": str(e)})

            # Fallback to DuckDuckGo
            try:
                result = await self._duckduckgo_client().search(
                    [topic],
                    depth="basic",
                )
                fallback_time = time.time() - start
                logger.info(
                    "scout_search_fallback_succeeded",
                    provider="duckduckgo",
                    duration_ms=int(fallback_time * 1000),
                    results_count=len(result),
                )
                if on_event:
                    sources, sources_total = self._limit_metadata_list(
                        self._extract_domains(result)
                    )
                    source_urls, source_urls_total = self._limit_metadata_list(
                        [entry.url for entry in result if isinstance(entry, SearchResult)]
                    )
                    metadata = {
                        "results": len(result),
                        "provider": "DuckDuckGo",
                        "query": topic,
                        "sources": sources,
                        "sources_total": sources_total,
                    }
                    if source_urls:
                        metadata["source_urls"] = source_urls
                        metadata["source_urls_total"] = source_urls_total
                    on_event(
                        "scout",
                        f"Fallback succeeded: {len(result)} results",
                        "tools",
                        metadata,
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

    async def _timed_social_search(
        self,
        topic: str,
        x_focus: str = "",
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> list:
        """
        Combined web + X/Twitter search with timing.

        Uses x.ai agent with both web_search and x_search tools enabled.
        Falls back to regular web search if X search is unavailable.
        """
        start = time.time()
        logger.debug("scout_social_search_start", topic_preview=topic[:50], x_focus_preview=x_focus[:50] if x_focus else "")
        
        if on_event:
            on_event(
                "scout",
                "Querying x.ai with web + X/Twitter",
                "tools",
                {"provider": "x.ai", "search_mode": "web_x"},
            )

        # Ensure XAI client is available
        xai_client = self._xai_search_client()

        try:
            # Build combined query with X focus
            query = topic
            if x_focus and x_focus != topic:
                query = f"{topic} (X/Twitter focus: {x_focus})"

            # Use search_with_social for combined results
            result = await xai_client.search_with_social(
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
            if on_event:
                sources, sources_total = self._limit_metadata_list(
                    self._extract_domains(result)
                )
                source_urls, source_urls_total = self._limit_metadata_list(
                    [entry.url for entry in result if isinstance(entry, SearchResult)]
                )
                metadata = {
                    "results": len(result),
                    "duration_ms": int(social_time * 1000),
                    "provider": "x.ai",
                    "query": topic,
                    "sources": sources,
                    "sources_total": sources_total,
                    "search_mode": "web_x",
                }
                if source_urls:
                    metadata["source_urls"] = source_urls
                    metadata["source_urls_total"] = source_urls_total
                on_event(
                    "scout",
                    f"Found {len(result)} results from {sources_total} sources",
                    "tools",
                    metadata,
                )
            return result

        except Exception as e:
            logger.warning(
                "scout_social_search_failed",
                error=str(e),
                error_type=type(e).__name__,
                attempting_fallback="web_only",
            )
            if on_event:
                on_event("scout", "X search failed, falling back to web only", "tools", {"error": str(e)})

            # Fall back to regular web search
            try:
                result = await self._timed_search(topic, on_event)
                return result
            except Exception as fallback_error:
                logger.error(
                    "scout_social_search_fallback_failed",
                    social_error=str(e),
                    fallback_error=str(fallback_error),
                )
                raise

    async def _timed_market_snapshot(
        self,
        tickers: list[str],
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> dict:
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
            if on_event:
                tickers, tickers_total = self._limit_metadata_list(list(result.keys()))
                data_sources = self._extract_market_sources(result)
                ticker_values = self._build_ticker_value_items(result, tickers)
                on_event(
                    "scout",
                    f"Fetched {len(result)} ticker prices",
                    "tools",
                    {
                        "tickers": tickers,
                        "tickers_total": tickers_total,
                        "ticker_values": ticker_values,
                        "data_sources": data_sources,
                        "duration_ms": int(market_time * 1000),
                    },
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

    async def _timed_macro_fetch(
        self,
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> dict:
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
            if on_event:
                indicators, indicators_total = self._limit_metadata_list(
                    list(result.keys())
                )
                data_sources = ["openbb"] if indicators_total > 0 else []
                indicator_values = self._build_indicator_value_items(result, indicators)
                on_event(
                    "scout",
                    f"Fetched {len(result)} macro indicators",
                    "tools",
                    {
                        "indicators": indicators,
                        "indicators_total": indicators_total,
                        "indicator_values": indicator_values,
                        "data_sources": data_sources,
                        "duration_ms": int(macro_time * 1000),
                    },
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

    @staticmethod
    def _normalize_domain(url: str) -> str | None:
        if not url:
            return None
        parsed = urlparse(url)
        if not parsed.netloc and "://" not in url:
            parsed = urlparse(f"https://{url}")
        domain = parsed.netloc.strip()
        return domain or None

    def _extract_domains(self, results: Sequence[SearchResult]) -> list[str]:
        domains: list[str] = []
        seen: set[str] = set()
        for result in results:
            domain = self._normalize_domain(result.url)
            if domain and domain not in seen:
                domains.append(domain)
                seen.add(domain)
        return domains

    def _extract_domains_from_urls(self, urls: Sequence[str]) -> list[str]:
        domains: list[str] = []
        seen: set[str] = set()
        for url in urls:
            domain = self._normalize_domain(url)
            if domain and domain not in seen:
                domains.append(domain)
                seen.add(domain)
        return domains

    def _extract_market_sources(self, market_data: dict[str, MarketDataSnapshot]) -> list[str]:
        sources: list[str] = []
        seen: set[str] = set()
        for entry in market_data.values():
            source: str | None = None
            if isinstance(entry, MarketDataSnapshot):
                source = entry.source
            elif isinstance(entry, dict):
                source = entry.get("source")
            if source and source not in seen:
                sources.append(source)
                seen.add(source)
        return sources

    def _build_ticker_value_items(
        self,
        market_data: dict[str, MarketDataSnapshot],
        tickers: Sequence[str],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for ticker in tickers:
            entry = market_data.get(ticker)
            if entry is None:
                continue
            if isinstance(entry, MarketDataSnapshot):
                price = entry.price
                currency = entry.currency
                change_percent = entry.change_percent
                source = entry.source
            elif isinstance(entry, dict):
                price = entry.get("price")
                currency = entry.get("currency")
                change_percent = entry.get("change_percent")
                source = entry.get("source")
            else:
                continue

            item: dict[str, Any] = {"ticker": ticker}
            if isinstance(price, (int, float)):
                item["price"] = float(price)
            if isinstance(currency, str) and currency:
                item["currency"] = currency
            if isinstance(change_percent, (int, float)):
                item["change_percent"] = float(change_percent)
            if isinstance(source, str) and source:
                item["source"] = source
            items.append(item)
        return items

    def _build_indicator_value_items(
        self,
        macro_data: dict[str, Any],
        indicators: Sequence[str],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for indicator in indicators:
            value = macro_data.get(indicator)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                items.append({"indicator": indicator, "value": float(value)})
            elif isinstance(value, str) and value.strip():
                items.append({"indicator": indicator, "value": value.strip()})
        return items

    def _limit_metadata_list(self, items: Sequence[str]) -> tuple[list[str], int]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in items:
            if not isinstance(item, str):
                continue
            value = item.strip()
            if not value or value in seen:
                continue
            cleaned.append(value)
            seen.add(value)
        total = len(cleaned)
        return cleaned[:MAX_METADATA_ITEMS], total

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
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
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
        from vestry.infrastructure.clients.xai_agent import (
            AgentProgress,
            XAIAgentClient,
        )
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
        if not resolve_provider_api_key(
            "xai", deployment_fallback=settings.xai_api_key or settings.grok_api_key
        ):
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
        
        if on_event:
            on_event("scout", f"Starting agentic research (max {max_turns} turns)", "tools", {"max_turns": max_turns, "tools": tools})

        # Progress wrapper
        def progress_wrapper(progress: AgentProgress):
            logger.debug(
                "scout_execute_agentic_progress",
                turn=progress.turn,
                tool_calls_count=len(progress.tool_calls),
                reasoning_tokens=progress.reasoning_tokens,
            )
            if on_event:
                on_event("scout", f"Turn {progress.turn}: {len(progress.tool_calls)} tool calls", "tools", {
                    "turn": progress.turn,
                    "tool_calls": len(progress.tool_calls),
                })
            if on_progress:
                on_progress(progress)

        # Build parallel tasks for market/macro data (runs alongside agentic search)
        parallel_tasks = []
        task_names = []

        # Market data task
        if directives.target_tickers:
            logger.debug(
                "scout_agentic_market_fetch",
                tickers=directives.target_tickers,
                tickers_count=len(directives.target_tickers),
            )
            if on_event:
                tickers_preview, tickers_total = self._limit_metadata_list(
                    directives.target_tickers
                )
                on_event(
                    "scout",
                    "Fetching ticker prices",
                    "tools",
                    {"tickers": tickers_preview, "tickers_total": tickers_total},
                )
            parallel_tasks.append(self._timed_market_snapshot(directives.target_tickers, on_event))
            task_names.append("market")
        else:
            parallel_tasks.append(self._empty_dict())
            task_names.append("market_skip")

        # Macro data task
        if directives.fetch_macro:
            logger.debug("scout_agentic_macro_fetch")
            if on_event:
                on_event("scout", "Fetching macro indicators", "tools", None)
            parallel_tasks.append(self._timed_macro_fetch(on_event))
            task_names.append("macro")
        else:
            parallel_tasks.append(self._empty_dict())
            task_names.append("macro_skip")

        try:
            # Execute agentic task AND market/macro fetches in parallel
            async def run_agentic():
                return await agent.execute_agentic(
                    query=query,
                    tools=tools,
                    max_turns=max_turns,
                    enable_citations=settings.xai_inline_citations_enabled,
                    on_progress=progress_wrapper,
                )

            logger.debug("scout_agentic_parallel_start", tasks=["agentic"] + task_names)
            all_results = await asyncio.gather(
                run_agentic(),
                *parallel_tasks,
                return_exceptions=True,
            )

            # Unpack results
            result = all_results[0]
            if isinstance(result, Exception):
                raise result
            market_data = self._safe_unpack(all_results[1], {})
            macro_data = self._safe_unpack(all_results[2], {})

            logger.info(
                "scout_execute_agentic_complete",
                turns_used=result.turns_used,
                tool_calls_count=len(result.tool_calls),
                market_tickers_count=len(market_data),
                macro_keys_count=len(macro_data),
            )

            # Parse citations
            _, parsed_citations = parse_inline_citations(
                result.content,
                result.inline_citations,
            )
            citation_meta = get_citation_metadata(parsed_citations)

            if on_event and result.citations:
                sources, sources_total = self._limit_metadata_list(
                    self._extract_domains_from_urls(result.citations)
                )
                source_urls, source_urls_total = self._limit_metadata_list(
                    result.citations
                )
                if sources_total > 0:
                    on_event(
                        "scout",
                        f"Collected {sources_total} sources",
                        "tools",
                        {
                            "provider": "x.ai",
                            "search_mode": "agentic",
                            "query": query,
                            "sources": sources,
                            "sources_total": sources_total,
                            "source_urls": source_urls,
                            "source_urls_total": source_urls_total,
                        },
                    )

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

            # Create payload with market/macro data
            payload = IntelligencePayload(
                source="scout:xai_agentic",
                timestamp=datetime.now(timezone.utc).isoformat(),
                query=query,
                intent=intent,
                summary=result.content,
                signals=signals,
                market_data=market_data,
                macro_data=macro_data,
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
            logger.info(
                "scout_execute_agentic_fallback",
                reason="falling_back_to_regular_execute",
            )
            fallback_directives = directives.model_copy(
                update={"use_agentic_mode": False}
            )
            return await self.execute(fallback_directives, on_event=on_event)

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
            # English
            "afford", "buy", "purchase", "cost", "price", "budget",
            "trip", "travel", "vacation", "holiday", "flight", "hotel",
            "how much", "expensive", "cheap", "cheapest", "worth",
            # Chinese
            "购买", "买", "价格", "多少钱", "划算", "便宜", "贵",
            "预算", "花费", "消费", "费用", "开销", "负担",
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
            "CNY": 1.1, "RMB": 1.1, "¥": 1.1,
            "JPY": 0.052,
            "CHF": 8.8,
            "SGD": 5.8,
        }
        
        prices_found = []
        breakdown = {}
        total_prices = []  # Prices explicitly marked as "total"
        
        # Multiple patterns for better coverage
        patterns = [
            # Pattern 1: Currency symbol before number: $1,234 or ¥18,800 or € 1,234
            r'(?:US\s*\$|HK\s*\$|\$|€|£|¥)\s*([\d,]+(?:\.\d{1,2})?)',
            # Pattern 2: Number followed by currency word: 1234 USD, 18800 CNY
            r'([\d,]+(?:\.\d{1,2})?)\s*(?:USD|HKD|EUR|GBP|CNY|RMB|JPY|CHF|SGD|dollars?|euros?)',
            # Pattern 3: Number followed by Chinese currency unit: 18800元
            r'([\d,]+(?:\.\d{1,2})?)\s*(?:元|人民币)',
            # Pattern 4: Ranges like $3,000-$5,000 or ¥18,000-¥22,000
            r'(?:\$|¥|€|£)\s*([\d,]+(?:\.\d{1,2})?)\s*(?:-|–|~|to)\s*(?:\$|¥|€|£)?\s*([\d,]+(?:\.\d{1,2})?)',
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
            if "CHF" in context_upper or "franc" in context.lower():
                return 8.8
            if "SGD" in context_upper or "singapore" in context.lower():
                return 5.8
            if "元" in context or "人民币" in context or "RMB" in context_upper or "CNY" in context_upper:
                return 1.1
            if "¥" in context:
                # Distinguish JPY vs CNY: JPY prices are typically much larger
                if "yen" in context.lower() or "japan" in context.lower() or "JPY" in context_upper:
                    return 0.052
                return 1.1  # Default ¥ to CNY
            # Default to USD
            return 7.8
        
        def categorize_price(context_lower: str, hkd_amount: float):
            """Categorize price by context and add to breakdown."""
            if any(k in context_lower for k in [
                "total", "budget", "overall", "grand total", "all-in",
                "总价", "总计", "合计",
            ]):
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
                
                # Handle range patterns (pattern 4)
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
        
        # Sanity check: reasonable budget range (HKD 100 - 10,000,000)
        # Covers everything from small purchases to luxury goods / property deposits
        if 100 <= total <= 10_000_000:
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
