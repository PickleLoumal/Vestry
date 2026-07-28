---
name: mkt-yfinance-data
display_name: "yfinance-data"
version: "3"
priority: 50
enabled_by_default: true
description: "Retrieve current and historical market prices through Vestry's verified market-data tools."
when_to_use: "Use for current prices, price history, performance, trends, highs/lows, drawdowns, and market charts."
context: inline
---

# Market data

Use Vestry's market-data tools. Do not install packages, write Python, or call a
provider directly from chat.

## Tool routing

- Current quote plus any history, trend, performance, range, or chart request:
  call `market_quote_history` exactly once with the widest period needed.
- Current quote only: `market_snapshot` is allowed, but
  `market_quote_history` is preferred when follow-up trend analysis is likely.
- Portfolio covariance/risk calculations only: `market_historical_returns`.
- Explicit macroeconomic questions only: `market_macro_indicators`.

Never call `market_snapshot` and `market_quote_history` for the same ticker in
one turn. Never request overlapping history windows; request the widest one and
derive shorter observations from it. Do not call macro indicators merely to
answer a price or price-history question.

## Answer contract

Use only returned evidence for factual claims. Render exact quantities as their
canonical display values, with ticker, date/period, scenario, and metric scope
beside them. Qualitative or comparative claims whose support is not fully
expressed by visible values use only exact current-turn citation aliases. If a
market tool fails or returns no evidence, say that current market data is
unavailable; do not infer or invent prices, dates, returns, highs, or lows.
Never reuse an alias from an earlier turn.

State that Yahoo Finance data is delayed and intended for research, not order
execution, when the distinction matters.
