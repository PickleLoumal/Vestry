---
name: tm-us-stock-analysis
display_name: US stock analysis
domain: investing
version: "3"
priority: 46
description: "Analyze a US-listed public company using cited filings, canonical prices, transparent fundamentals, valuation, technical context, peers, and risks."
when_to_use: "Use for a US stock overview, fundamental or technical analysis, public-company comparison, valuation, or investment research report."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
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

Use `analysis_exec` for growth, margins, cash conversion, returns on capital,
capitalization, valuation, price returns, moving averages, RSI/MACD
illustrations, peer comparisons, and sensitivities. Reconcile fiscal periods,
currency, units, reported versus adjusted metrics, diluted shares, adjusted
price basis, and common dates. A chart pattern or indicator is context, not a
forecast.

Return company and industry context, what changed, financial quality, valuation,
price/technical context, peer evidence, thesis and counter-thesis, catalysts,
risks, monitoring observations, and a source appendix. Do not fabricate a
consensus target, technical field, recommendation, or missing company fact.
Read companion references only for methodology or output structure.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
