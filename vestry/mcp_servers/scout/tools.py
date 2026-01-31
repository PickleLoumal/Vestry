"""
Scout MCP tool specifications.
"""

from __future__ import annotations

from typing import Any

from vestry.mcp_servers.base import ToolSpec


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
    }


SCOUT_TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="scout_web_search",
        server="scout",
        description=(
            "Search the web for real-time information, news, prices, and market updates. "
            "Use when external data or current events are required. "
            "OUTPUT FIELDS: summary (str), extracted_price (float|null - price in HKD for product queries), "
            "signals (list), source_urls (list). "
            "For price queries, use output field 'extracted_price' for injection."
        ),
        input_schema=_schema(
            {
                "query": {"type": "string", "description": "Search query"},
            },
            required=["query"],
        ),
        output_schema={
            "type": "object",
            "description": "IntelligencePayload",
            "properties": {
                "summary": {"type": "string"},
                "extracted_price": {"type": "number", "description": "Price in HKD (null if not a price query)"},
                "signals": {"type": "array"},
                "source_urls": {"type": "array"},
            },
        },
        tags=["scout", "search", "web", "price"],
        examples=[
            "What's the current price of Apple Vision Pro?",
            "Latest Fed interest rate news",
        ],
    ),
    ToolSpec(
        name="scout_x_search",
        server="scout",
        description=(
            "Search X/Twitter for real-time market sentiment and social signals. "
            "Requires x.ai X search to be enabled."
        ),
        input_schema=_schema(
            {
                "query": {"type": "string", "description": "Search query"},
                "x_focus": {
                    "type": "string",
                    "description": "Optional X/Twitter-specific focus or syntax",
                },
            },
            required=["query"],
        ),
        output_schema={"type": "object", "description": "IntelligencePayload"},
        tags=["scout", "search", "social", "x"],
        examples=[
            "Market sentiment for $TSLA",
            "X chatter about Apple Vision Pro launch",
        ],
    ),
    ToolSpec(
        name="scout_market_snapshot",
        server="scout",
        description="Fetch real-time market data for tickers (equities, FX, crypto).",
        input_schema=_schema(
            {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of tickers, e.g., ['AAPL', 'BTC-USD', 'USDJPY=X']",
                },
            },
            required=["tickers"],
        ),
        output_schema={"type": "object", "description": "IntelligencePayload"},
        tags=["scout", "market", "snapshot"],
        examples=["Get market snapshot for AAPL and BTC-USD"],
    ),
    ToolSpec(
        name="scout_macro_data",
        server="scout",
        description="Fetch macroeconomic indicators (CPI, GDP, rates).",
        input_schema=_schema({}),
        output_schema={"type": "object", "description": "IntelligencePayload"},
        tags=["scout", "macro"],
        examples=["Fetch latest CPI and GDP indicators"],
    ),
    ToolSpec(
        name="scout_full_intelligence",
        server="scout",
        description=(
            "Run combined intelligence gathering: web search, market snapshot, and macro data "
            "based on provided directives."
        ),
        input_schema=_schema(
            {
                "query": {"type": "string", "description": "Search query"},
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of tickers to fetch market data for",
                },
                "fetch_macro": {
                    "type": "boolean",
                    "description": "Whether to fetch macroeconomic indicators",
                },
                "use_x_search": {
                    "type": "boolean",
                    "description": "Enable X/Twitter search if available",
                },
                "x_focus": {
                    "type": "string",
                    "description": "Optional X/Twitter-specific focus or syntax",
                },
                "use_agentic_mode": {
                    "type": "boolean",
                    "description": "Enable agentic multi-turn research (higher cost)",
                },
                "max_turns": {
                    "type": "integer",
                    "description": "Maximum agent turns when agentic mode is enabled",
                },
                "should_search": {
                    "type": "boolean",
                    "description": "Override whether to run web search (defaults to query presence)",
                },
            }
        ),
        output_schema={"type": "object", "description": "IntelligencePayload"},
        tags=["scout", "search", "market", "macro"],
        examples=[
            "Summarize recent news and market data for NVDA",
            "Research macro outlook and key risk indicators",
        ],
    ),
]
