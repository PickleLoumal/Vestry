---
name: mkt-etf-premium
display_name: ETF premium and discount
version: "2"
priority: 50
description: "Compare an ETF's verified market price with a dated issuer or exchange NAV observation."
when_to_use: "Use for ETF premium/discount, NAV divergence, creation-redemption context, or a dated dislocation review."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# ETF premium and discount

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-etf-premium","resource":"domain-method.md"}`. The companion
domain method is mandatory for method selection, calculations, validation, and
interpretation.

Use `market_quote_history` for the ETF market price. Use `web_search` for a NAV
or indicative value from the fund sponsor, exchange, or another clearly identified
source. Match timestamp, currency, share class, and valuation date before comparing;
a stale closing NAV must not be labeled a live premium.

Use `analysis_exec` for premium/discount, change decomposition, and scenario
tables. Treat explanations involving authorized participants, hedging, liquidity,
or market structure as hypotheses unless current evidence directly supports them.
If no comparable NAV observation exists, the premium is unavailable.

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
