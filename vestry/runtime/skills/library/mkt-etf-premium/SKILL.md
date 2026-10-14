---
name: mkt-etf-premium
display_name: ETF premium and discount
domain: markets
version: "4"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
