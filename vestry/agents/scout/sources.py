"""
Data source clients for Scout.
Implements Resiliency (Retries) and Async IO.

Search Providers:
- GeminiSearchClient: Gemini Google Search grounding
- XAISearchClient: x.ai Agent Tools
- DuckDuckGo: Free fallback
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any, Literal

from vestry.config import settings
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseTextDelta,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key

# Fallback search
try:
    from duckduckgo_search import DDGS
except ImportError:
    DDGS = None

from .models import MarketDataSnapshot, SearchResult

logger = get_logger(__name__)

# Maximum number of citations to process from x.ai responses
# x.ai can return many citations; we limit to keep SearchResult list manageable
MAX_CITATIONS_TO_PROCESS = 50

try:
    import yfinance as yf  # type: ignore
except Exception:
    yf = None

try:
    from openbb import obb  # type: ignore
except ImportError:
    obb = None


class XAISearchClient:
    """
    x.ai Agent Search Client implementing ISearchClient interface.

    Uses x.ai Agent Tools with streaming mode for web search.
    Maps x.ai agent responses to SearchResult format.

    Features:
    - Web search via web_search() tool
    - X/Twitter search via x_search() tool (when enabled)
    - Inline citations extraction
    - Automatic fallback to DuckDuckGo on failure
    """

    def __init__(self):
        """Initialize x.ai search client."""
        self._agent = None

    @property
    def agent(self):
        """Lazy-load XAIAgentClient."""
        if self._agent is None:
            from vestry.infrastructure.clients.xai_agent import XAIAgentClient

            self._agent = XAIAgentClient()
        return self._agent

    async def search(
        self,
        queries: list[str],
        depth: Literal["basic", "advanced"] = "basic",
    ) -> list[SearchResult]:
        """
        Execute web search using x.ai agent.

        Maps x.ai agent response to SearchResult format for compatibility
        with existing Scout pipeline.

        Args:
            queries: List of search queries.
            depth: "basic" for quick results (max_turns=3),
                   "advanced" for deeper analysis (max_turns=7).

        Returns:
            List of SearchResult objects.
        """
        if not resolve_provider_api_key(
            "xai", deployment_fallback=settings.xai_api_key or settings.grok_api_key
        ):
            logger.warning(
                "xai_search_no_key",
                msg="XAI_API_KEY not configured, returning empty results",
            )
            return []

        # Combine queries for efficient agent execution
        # x.ai agent can handle complex multi-part queries
        if len(queries) > 1:
            combined_query = f"Research the following topics: {'; '.join(queries)}"
        else:
            combined_query = queries[0]

        # Set max_turns based on depth
        max_turns = 3 if depth == "basic" else 7

        logger.info(
            "xai_search_start",
            query_count=len(queries),
            depth=depth,
            max_turns=max_turns,
        )

        try:
            from vestry.infrastructure.ai_usage import ai_usage_scope

            with ai_usage_scope(scenario="scout"):
                result = await self.agent.search_with_agent(
                    query=combined_query,
                    max_turns=max_turns,
                    enable_citations=settings.xai_inline_citations_enabled,
                )

            # Map citations to SearchResult format
            search_results = []

            # Create results from citations (URLs with relevance ordering)
            for i, url in enumerate(result.citations[:MAX_CITATIONS_TO_PROCESS]):
                search_results.append(
                    SearchResult(
                        title=f"Source {i + 1}",  # x.ai doesn't return titles
                        url=url,
                        content=result.content,  # Shared summary content
                        score=1.0 - (i * 0.01),  # Decreasing score by order
                        source="xai_web_search",
                    )
                )

            # If no citations, create a single result with the content
            if not search_results and result.content:
                search_results.append(
                    SearchResult(
                        title="x.ai Agent Summary",
                        url="",
                        content=result.content,
                        score=1.0,
                        source="xai_web_search",
                    )
                )

            logger.info(
                "xai_search_complete",
                results_count=len(search_results),
                citations_count=len(result.citations),
                tool_calls=len(result.tool_calls),
            )

            return search_results

        except Exception as e:
            logger.error(
                "xai_search_error",
                error=str(e),
                query=combined_query[:100],
            )
            return []

    async def search_with_social(
        self,
        queries: list[str],
        include_x: bool = True,
        depth: Literal["basic", "advanced"] = "basic",
    ) -> list[SearchResult]:
        """
        Execute search with both web and X/Twitter sources.

        Args:
            queries: List of search queries.
            include_x: Enable X/Twitter search.
            depth: Search depth.

        Returns:
            List of SearchResult objects from both sources.
        """
        if not resolve_provider_api_key(
            "xai", deployment_fallback=settings.xai_api_key or settings.grok_api_key
        ):
            return []

        combined_query = (
            f"Research the following topics: {'; '.join(queries)}"
            if len(queries) > 1
            else queries[0]
        )

        max_turns = 3 if depth == "basic" else 7

        logger.info(
            "xai_social_search_start",
            query_count=len(queries),
            include_x=include_x,
        )

        try:
            from vestry.infrastructure.ai_usage import ai_usage_scope

            with ai_usage_scope(scenario="scout"):
                result = await self.agent.search_with_social(
                    query=combined_query,
                    include_web=True,
                    include_x=include_x and settings.xai_x_search_enabled,
                    max_turns=max_turns,
                )

            # Map to SearchResult with source differentiation
            search_results = []

            # Parse inline citations for source type
            for i, ic in enumerate(result.inline_citations[:MAX_CITATIONS_TO_PROCESS]):
                source_type = ic.get("source_type", "web")
                url = ic.get("url", "")

                search_results.append(
                    SearchResult(
                        title=f"{'X' if source_type == 'x' else 'Web'} Source {i + 1}",
                        url=url,
                        content=result.content,
                        score=1.0 - (i * 0.01),  # Finer granularity for more citations
                        source=f"xai_{source_type}_search",
                    )
                )

            # Fallback to plain citations
            if not search_results:
                for i, url in enumerate(result.citations[:MAX_CITATIONS_TO_PROCESS]):
                    search_results.append(
                        SearchResult(
                            title=f"Source {i + 1}",
                            url=url,
                            content=result.content,
                            score=1.0 - (i * 0.01),  # Finer granularity for more citations
                            source="xai_web_search",
                        )
                    )

            # Ensure at least one result if content exists
            if not search_results and result.content:
                search_results.append(
                    SearchResult(
                        title="x.ai Agent Summary",
                        url="",
                        content=result.content,
                        score=1.0,
                        source="xai_agent",
                    )
                )

            logger.info(
                "xai_social_search_complete",
                results_count=len(search_results),
                web_calls=result.metadata.get("web_search_calls", 0),
                x_calls=result.metadata.get("x_search_calls", 0),
            )

            return search_results

        except Exception as e:
            logger.error(
                "xai_social_search_error",
                error=str(e),
            )
            return []

    async def close(self) -> None:
        """Clean up resources."""
        if self._agent:
            await self._agent.close()
            self._agent = None


class GeminiSearchClient:
    """
    Gemini Search client implementing Scout's search interface.

    Uses Gemini's native Google Search grounding and maps returned grounding
    sources into Scout SearchResult rows.
    """

    provider_name = "Gemini Google Search"

    def __init__(
        self,
        *,
        client: Any | None = None,
        model: str | None = None,
    ) -> None:
        self._client = client
        self._model = model or settings.gemini_model

    @property
    def client(self) -> Any:
        if self._client is None:
            from vestry.infrastructure.clients.gemini_responses import (
                GeminiResponsesClient,
            )

            self._client = GeminiResponsesClient()
        return self._client

    async def search(
        self,
        queries: list[str],
        depth: Literal["basic", "advanced"] = "basic",
    ) -> list[SearchResult]:
        if self._client is None and not resolve_provider_api_key(
            "gemini", deployment_fallback=settings.gemini_api_key
        ):
            logger.warning(
                "gemini_search_no_key",
                msg="GEMINI_API_KEY not configured, returning empty results",
            )
            return []

        combined_query = (
            f"Research the following topics with current web sources: {'; '.join(queries)}"
            if len(queries) > 1
            else queries[0]
        )
        max_output_tokens = 1024 if depth == "basic" else 2048

        logger.info(
            "gemini_search_start",
            query_count=len(queries),
            depth=depth,
            model=self._model,
        )

        try:
            stream = await self.client.create(
                model=self._model,
                input=[
                    {
                        "role": "user",
                        "content": (
                            "Use Google Search grounding to answer with a concise "
                            f"research summary and cite current sources.\n\n{combined_query}"
                        ),
                    }
                ],
                tools=[{"type": "web_search"}],
                stream=True,
                temperature=0.2,
                max_output_tokens=max_output_tokens,
                metadata={"usage_scenario": "scout"},
            )

            content_parts: list[str] = []
            completed: ResponseCompleted | None = None
            async for event in stream:
                if isinstance(event, ResponseTextDelta):
                    content_parts.append(event.text)
                elif isinstance(event, ResponseCompleted):
                    completed = event

            content = "".join(content_parts).strip()
            sources = completed.sources if completed is not None else []
            search_results: list[SearchResult] = []
            for index, source in enumerate(sources[:MAX_CITATIONS_TO_PROCESS]):
                search_results.append(
                    SearchResult(
                        title=source.title or f"Google Search Source {index + 1}",
                        url=source.url,
                        content=content,
                        score=1.0 - (index * 0.01),
                        source="gemini_google_search",
                    )
                )

            logger.info(
                "gemini_search_complete",
                results_count=len(search_results),
                sources_count=len(sources),
            )
            return search_results
        except Exception as e:
            logger.error(
                "gemini_search_error",
                error=str(e),
                query=combined_query[:100],
            )
            return []

    async def close(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            await close()
        self._client = None


class DuckDuckGoSearchClient:
    """
    DuckDuckGo search client as a free fallback.

    Used when x.ai is not configured or unavailable.
    """

    def __init__(self, max_results: int = 5):
        self.max_results = max_results

    async def search(
        self, queries: list[str], depth: str = "basic"
    ) -> list[SearchResult]:
        """Execute search using DuckDuckGo."""
        if not DDGS:
            logger.warning("duckduckgo_search not installed, returning empty results")
            return []

        results = []

        def run_ddg(q: str) -> list:
            try:
                with DDGS() as ddgs:
                    return list(ddgs.text(q, max_results=self.max_results))
            except Exception as e:
                logger.error(f"DDG search error: {e}")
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

    async def close(self) -> None:
        """No cleanup needed for DuckDuckGo."""
        pass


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
                        change_percent=float(change_percent) if change_percent is not None else None,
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
            price = full_info.get("regularMarketPrice") or full_info.get("previousClose")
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
                    change_percent=float(change_percent) if change_percent is not None else None,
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
            logger.warning(
                "scout_macro_fetch_error",
                error=str(e),
                error_type=type(e).__name__,
            )

        return data
