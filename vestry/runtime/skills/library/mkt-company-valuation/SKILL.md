---
name: mkt-company-valuation
display_name: Company valuation
domain: markets
version: "3"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
