---
name: mkt-earnings-preview
display_name: Earnings preview
version: "2"
priority: 50
description: "Prepare a sourced pre-earnings briefing from issuer disclosures, filings, market history, and clearly attributed expectations."
when_to_use: "Use before an upcoming earnings report to review the event date, company guidance, external expectations, prior results, and key watch items."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Earnings preview

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-earnings-preview","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Use `web_search` for the issuer's confirmed reporting date, latest filings,
guidance, and clearly identified expectation sources. Prefer investor relations,
regulators, and exchanges; label third-party consensus as third-party consensus.
Use `market_quote_history` for pre-event price context and prior reaction windows.

Use `analysis_exec` for growth comparisons, guidance ranges, historical beat/miss
tables, and scenario sensitivities. Separate reported history, management guidance,
external estimates, and your derived scenarios. Do not invent consensus data when
only a headline or incomplete snippet is available.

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
