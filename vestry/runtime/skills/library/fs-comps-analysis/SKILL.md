---
name: fs-comps-analysis
display_name: Comparable companies analysis
domain: finance
version: "6"
priority: 80
description: "Build a sourced comparable-company valuation using reconciled operating metrics, canonical prices, and transparent peer selection."
when_to_use: "Use for trading comps, peer multiples, valuation benchmarking, implied valuation, or comparable-company analysis."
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

# Comparable companies analysis

## Required domain resource

Read `domain-method.md` in full before selecting peers, normalizing valuation
inputs, calculating multiples, or deriving an implied subject valuation.

Define the subject, valuation date, reporting currency, sector, geography,
business model, size, growth, margins, and requested multiples. Use
`web_search` for primary filings, issuer materials, consensus claims, debt,
cash, diluted shares, and segment facts. Use one aligned
`market_quote_history` window for the subject and public peers. Use
`market_fx_rates` for explicit cross-currency normalization and
`market_macro_indicators` only for a dated macro input.

Select peers from cited business evidence, not name recognition. Explain
inclusions and exclusions. Reconcile fiscal calendars, LTM/NTM definitions,
reported versus adjusted metrics, lease/debt treatment, minority interests,
share counts, and units before comparison.

Use `vql_query` on linked inputs for enterprise-value bridges, multiples, margins
and implied valuation ranges. Use `analysis_exec` for percentile interpolation or regression. Do not invent forward estimates or use
uncited terminal defaults.

For a requested spreadsheet, create a sourced `.xlsx` through
`$VESTRY_OUTPUTS_DIR` using installed Python libraries. Include raw observations,
normalization notes, formulas, valuation output, and reconciliation checks,
then `$VESTRY_RESULTS_PATH`.
