---
name: ar-daily-stock-analysis
display_name: Daily stock analysis
domain: investing
version: "6"
priority: 44
description: "Build a sourced daily review of named A-share, Hong Kong, or US stocks from verified prices and public news."
when_to_use: "Use for a daily multi-stock market review, price move explanation, or a concise watchlist briefing."
allowed_tools:
  - market_quote_history
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Daily stock analysis

## Required domain method

Read [domain-method.md](domain-method.md) before performing this analysis. It is
mandatory and owns the market-review definitions, calculations, ordering,
reconciliation, limitations, and evidence requirements.

For each ticker, fetch one widest required window with `market_quote_history`.
Use `web_search` for current issuer releases, exchange notices, regulatory
filings, and news; prefer primary sources. Separate observed price behavior
from explanations supported by dated sources.

Use `vql_query` metrics for dated close-to-close returns and benchmark differences.
Use `analysis_exec` for volatility and drawdown on the aligned external price series. Produce a concise table of observed facts, material
catalysts, risks, and what changed. Do not produce trading signals, target prices,
push notifications, or scheduled delivery unless a separate authorized product
workflow provides those actions.
