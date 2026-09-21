---
name: tm-us-stock-analysis
display_name: US stock analysis
version: "2"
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

Use only Vestry tools for facts. Resolve searchable reads with exact
`tool_search` + `use_tool`. Pass required current-turn
`{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value`
for one canonical quantity or literal, `record` for its complete evidence row,
or `result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor`. Publish derived results through
`$VESTRY_RESULTS_PATH` with unit, currency when applicable, precision, rounding, and
comparison scope. The runtime binds the complete inherited data manifest and execution receipt explicitly.
Continue running work with `analysis_write`; create files through `$VESTRY_OUTPUTS_DIR`
and expose them with `$VESTRY_RESULTS_PATH`. Never install packages, use external network access,
access private storage, or call providers from Python.
