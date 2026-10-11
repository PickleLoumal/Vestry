---
name: mkt-estimate-analysis
display_name: Estimate analysis
domain: markets
version: "3"
priority: 50
description: "Analyze attributed analyst or management estimates, ranges, and revisions without direct provider access."
when_to_use: "Use for EPS or revenue estimates, revision momentum, forecast ranges, or expectation comparisons for a public company."
allowed_tools:
  - web_search
  - market_quote_history
  - analysis_exec
  - analysis_write
---

# Estimate analysis

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-estimate-analysis","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Use `web_search` to obtain dated estimates from identifiable sources and separate
management guidance from external analyst consensus. Record forecast period,
currency, GAAP/non-GAAP basis, sample/source, and retrieval date. Use
`market_quote_history` only for market-price context.

Use `analysis_exec` for range midpoints, dispersion, revisions, growth, and
cross-period comparisons. Never merge estimates with different fiscal periods or
accounting bases without an explicit normalization. If a complete sourced estimate
series is unavailable, describe the gap rather than extrapolating one.

## Execution boundary

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
