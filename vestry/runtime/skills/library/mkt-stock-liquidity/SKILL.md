---
name: mkt-stock-liquidity
display_name: Stock liquidity analysis
version: "2"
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

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
market reads with exact `tool_search` + `use_tool`. Pass only needed current-turn
`{name, selection, evidence_ref}` inputs to `analysis_exec`; choose `value` for
one canonical quantity or literal, `record` for one complete evidence row, or
`result` for the full immutable tool result. In Python, read the selected JSON
from `$VESTRY_DATA_DIR` and inspect `$VESTRY_DATA_DIR` for its
canonical semantics. Publish every answerable result with `$VESTRY_RESULTS_PATH`, including
unit, currency when applicable, precision, rounding, and comparison scope. The runtime binds the
the complete inherited data manifest and execution receipt.
Continue running work with `analysis_write`; make missing data explicit.
