---
name: fs-comps-analysis
display_name: Comparable companies analysis
version: "2"
priority: 80
description: "Build a sourced comparable-company valuation using reconciled operating metrics, canonical prices, and transparent peer selection."
when_to_use: "Use for trading comps, peer multiples, valuation benchmarking, implied valuation, or comparable-company analysis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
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

Use `analysis_exec` for enterprise-value bridges, operating metrics, multiples,
percentiles, regression or growth/margin normalization, implied valuation
ranges, and sensitivities. Show subject-versus-peer tables, central tendency,
outliers, and the effect of peer removal. Do not invent forward estimates or use
uncited terminal defaults.

For a requested spreadsheet, create a sourced `.xlsx` through
`$VESTRY_OUTPUTS_DIR` using installed Python libraries. Include raw observations,
normalization notes, formulas, valuation output, and reconciliation checks,
then `$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Pass only required
current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`:
choose `value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Read selected JSON
with `$VESTRY_DATA_DIR` and inspect `anchor` for canonical semantics.
Publish derived values with `$VESTRY_RESULTS_PATH`, including unit, currency when
applicable, precision, rounding, and comparison scope. The runtime binds the
complete inherited data manifest and execution receipt explicitly. Continue running work with
`analysis_write`. Create files only through `$VESTRY_OUTPUTS_DIR` and expose them
with `$VESTRY_RESULTS_PATH`. Never install packages, use Office
runtime, access private storage, or call external providers from Python.
