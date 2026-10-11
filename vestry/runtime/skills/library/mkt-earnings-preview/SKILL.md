---
name: mkt-earnings-preview
display_name: Earnings preview
domain: markets
version: "3"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
