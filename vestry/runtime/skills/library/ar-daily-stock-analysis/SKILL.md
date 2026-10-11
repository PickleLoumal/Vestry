---
name: ar-daily-stock-analysis
display_name: Daily stock analysis
domain: investing
version: "4"
priority: 44
description: "Build a sourced daily review of named A-share, Hong Kong, or US stocks from verified prices and public news."
when_to_use: "Use for a daily multi-stock market review, price move explanation, or a concise watchlist briefing."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Daily stock analysis

## Required domain method

Read [domain-method.md](domain-method.md) before performing this analysis. It is
mandatory and owns the market-review definitions, calculations, ordering,
reconciliation, limitations, and evidence-bearing output requirements.

For each ticker, fetch one widest required window with `market_quote_history`.
Use `web_search` for current issuer releases, exchange notices, regulatory
filings, and news; prefer primary sources. Separate observed price behavior
from explanations supported by dated sources.

Use `analysis_exec` for returns, moving averages, volatility, drawdown, ranking,
or a cross-ticker comparison. Produce a concise table of observed facts, material
catalysts, risks, and what changed. Do not produce trading signals, target prices,
push notifications, or scheduled delivery unless a separate authorized product
workflow provides those actions.

## Execution boundary

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
