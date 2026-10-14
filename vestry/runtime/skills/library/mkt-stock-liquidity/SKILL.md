---
name: mkt-stock-liquidity
display_name: Stock liquidity analysis
domain: markets
version: "5"
priority: 50
description: "Assess stock liquidity from cited spread, volume, turnover, and market-depth observations when available."
when_to_use: "Use for bid-ask spread, average volume, turnover, slippage, market impact, or trading-liquidity questions."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Stock liquidity analysis

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-stock-liquidity","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Use `market_quote_history` for price history. Obtain spread, volume, shares
outstanding, exchange, and order-book observations through `web_search` from dated
exchange, issuer, or identifiable market sources. Do not infer live spread or depth
from closing prices, and do not label an undated volume figure as current.

Use `analysis_exec` for spread percentages, turnover, average-dollar-volume,
participation rates, or clearly labeled impact heuristics. State source timestamp,
market session, currency, observation window, and which dimensions are unavailable.
Do not present an impact estimate as an executable quote.

## Execution boundary

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
