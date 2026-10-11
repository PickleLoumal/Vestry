---
name: inv-sector-analysis
display_name: Sector analysis
domain: investing
version: "3"
priority: 58
description: "Compare market sectors on performance, breadth, fundamentals, valuation, macro sensitivity, and catalysts using aligned evidence."
when_to_use: "Use for sector rankings, rotation analysis, cyclical-versus-defensive positioning, sector valuation, leaders and laggards, or sector implementation choices."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Sector analysis

Confirm the market, sector-classification standard, sector universe, benchmark,
as-of date, lookback windows, reporting currency, and investment horizon. Use
`market_quote_history` for aligned sector, benchmark, and selected constituent
prices. Use `web_search` for index methodology, holdings, issuer fundamentals,
earnings and guidance, valuation inputs, regulatory developments, and
catalysts, preferring primary sources. Use `market_macro_indicators` for dated
macro premises and `market_fx_rates` only for explicit currency effects.

Use `analysis_exec` for total and relative returns, momentum across multiple
windows, volatility, drawdowns, breadth, concentration, contribution,
correlation, valuation distributions, earnings and margin changes, and
scenario sensitivities. Reconcile index membership dates, equal- versus
cap-weighting, dividends, currency, price calendars, fiscal periods, and
reported versus forward measures. Treat traditional cycle-sector mappings as
hypotheses to test against current evidence, not deterministic rules.

Return the regime and scope, ranked sector dashboard, performance and breadth,
fundamentals and valuation, macro sensitivities, constituent concentration,
leaders and laggards, catalysts, risks, favored/neutral/underweight scenarios,
implementation trade-offs, invalidation signals, and evidence appendix. Do not
invent current sector weights, consensus forecasts, or stock picks when the
required evidence is unavailable. Requested charts, tables, CSVs, or
spreadsheets are sourced analysis artifacts.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
