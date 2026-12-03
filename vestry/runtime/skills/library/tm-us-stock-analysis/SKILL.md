---
name: tm-us-stock-analysis
display_name: US stock analysis
domain: investing
version: "5"
priority: 46
description: "Analyze a US-listed public company using cited filings, canonical prices, transparent fundamentals, valuation, technical context, peers, and risks."
when_to_use: "Use for a US stock overview, fundamental or technical analysis, public-company comparison, valuation, or investment research report."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# US stock analysis

## Required domain resources

Read [domain-method.md](domain-method.md) before every analysis; it is mandatory
and owns the integrated workflow, definitions, reconciliation, scenarios, and
evidence requirements. Before a fundamental or valuation section, also read
[references/fundamental-analysis.md](references/fundamental-analysis.md) and
[references/financial-metrics.md](references/financial-metrics.md). Before a
technical section, read
[references/technical-analysis.md](references/technical-analysis.md). Before a
full or comparison report, read
[references/report-template.md](references/report-template.md).

Confirm ticker/listing, as-of date, horizon, and requested analysis depth. Use
`market_quote_history` for one aligned price window. Use `web_search` for SEC
filings, issuer materials, management guidance, ownership, events, and dated
external expectations, preferring primary sources. Use `market_fx_rates` only
for explicit cross-currency work and `market_macro_indicators` only for a named
current macro exposure.

Use `vql_query` on referenced statements and prices for growth, margins, cash conversion,
capitalization, returns and peer comparisons. Use `analysis_exec` for RSI/MACD and rolling
indicators over external price histories. Reconcile fiscal periods,
currency, units, reported versus adjusted metrics, diluted shares, adjusted
price basis, and common dates. A chart pattern or indicator is context, not a
forecast.

Do not fabricate a
consensus target, technical field, recommendation, or missing company fact.
