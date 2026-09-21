---
name: mkt-estimate-analysis
display_name: Estimate analysis
version: "2"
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

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
market reads with exact `tool_search` + `use_tool`. Pass only needed current-turn
`{name, selection, evidence_ref}` inputs to `analysis_exec`; choose `value` for
one canonical quantity or literal, `record` for one complete evidence row, or
`result` for the full immutable tool result. In Python, read the selected JSON
from `$VESTRY_DATA_DIR` and inspect `$VESTRY_DATA_DIR` for its
canonical semantics. Publish every answerable result with `$VESTRY_RESULTS_PATH`, including
unit, currency when applicable, precision, rounding, and comparison scope. The runtime binds the
the complete inherited data manifest and execution receipt.
Continue running work with `analysis_write`; make missing data explicit.
