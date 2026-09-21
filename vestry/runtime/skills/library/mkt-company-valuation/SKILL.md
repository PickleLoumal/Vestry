---
name: mkt-company-valuation
display_name: Company valuation
version: "2"
priority: 80
description: "Triangulate public-company value with DCF, comparable multiples, and optional sum-of-parts analysis from cited inputs."
when_to_use: "Use when the user asks what a public company is worth or requests DCF, comps, SOTP, implied price, or valuation sensitivity."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Company valuation

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-company-valuation","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Gather filed financial statements, share count, debt, cash, segment facts, and
peer metrics with `web_search`, preferring issuer and regulator sources. Use
`market_quote_history` for current price and dated price context. Use
`market_fx_rates` for an explicitly cross-currency valuation and
`market_macro_indicators` only when a dated macro input is required. Never use
uncited sector defaults as if they were company facts.

Use `analysis_exec` for DCF, trading-comps normalization, SOTP, enterprise-to-
equity bridges, blended ranges, and sensitivities. Keep each method's inputs,
currency, period, and assumptions explicit. If a method lacks sufficient inputs,
omit it and explain the evidence gap instead of manufacturing precision.

## Execution boundary

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
reads by exact name with `tool_search`, invoke them through `use_tool`, and pass
only needed current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result. Load inputs with
`$VESTRY_DATA_DIR`; publish results with `$VESTRY_RESULTS_PATH` including unit,
currency when applicable, precision, rounding, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt. Continue running work with
`analysis_write`. If a required fact is unavailable, narrow the conclusion.
