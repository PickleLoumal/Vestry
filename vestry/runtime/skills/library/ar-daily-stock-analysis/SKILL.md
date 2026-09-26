---
name: ar-daily-stock-analysis
display_name: Daily stock analysis
version: "2"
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

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
reads by exact name with `tool_search`, invoke them through `use_tool`, and pass
only needed current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result. read each
input with `$VESTRY_DATA_DIR`; publish answerable results with
`$VESTRY_RESULTS_PATH` including unit, currency when applicable, precision, rounding, and
`scope_relation="comparison"` for intentional cross-scope work. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue a running
execution with `analysis_write`.

If a required observation is unavailable, say so and narrow the conclusion.
Never substitute an uncited value, a stale profile claim, or a model estimate.
