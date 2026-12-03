---
name: inv-sector-analysis
display_name: Sector analysis
domain: investing
version: "5"
priority: 58
description: "Compare market sectors on performance, breadth, fundamentals, valuation, macro sensitivity, and catalysts using aligned evidence."
when_to_use: "Use for sector rankings, rotation analysis, cyclical-versus-defensive positioning, sector valuation, leaders and laggards, or sector implementation choices."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - market_fx_rates
  - web_search
  - vql_query
  - vql_describe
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

Use `vql_query` to compute comparable returns, breadth, concentration, earnings and margin changes from sourced observations. Use `analysis_exec` for covariance, drawdowns and path-dependent risk across aligned histories. Reconcile index membership dates, equal- versus
cap-weighting, dividends, currency, price calendars, fiscal periods, and
reported versus forward measures. Treat traditional cycle-sector mappings as
hypotheses to test against current evidence, not deterministic rules.

Do not
invent current sector weights, consensus forecasts, or stock picks when the
required evidence is unavailable. Requested charts, tables, CSVs, or
spreadsheets are sourced analysis artifacts.
