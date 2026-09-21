---
name: fs-earnings-preview-single
display_name: Earnings preview
version: "2"
priority: 64
description: "Prepare a sourced pre-earnings briefing for one public company using filings, investor materials, consensus evidence, and canonical price history."
when_to_use: "Use for an upcoming earnings preview, expectations check, KPI watchlist, guidance bridge, or pre-results risk brief."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Earnings preview

## Required domain resources

Read `domain-method.md` in full before collecting or comparing pre-event
expectations. Read `report-template.md` before producing a preview report
artifact.

Confirm the company, next reporting event, fiscal period, and as-of date. Use
`web_search` to gather the issuer's latest filings, earnings release,
investor materials, dated guidance, transcript or prepared remarks, and any
consensus estimate the user wants compared. Prefer primary documents; label
consensus or press claims by provider, publication date, contributor count when
available, and covered period. Use `market_quote_history` once for the widest
required price window and `market_macro_indicators` only when a named macro
exposure is material.

Use `analysis_exec` for guidance midpoints, like-for-like growth, margin and
EPS bridges, peer return comparisons, surprise thresholds, and scenario tables.
Align fiscal calendars, currencies, split-adjusted prices, reported-versus-
adjusted metrics, and common price dates. Never fabricate a missing estimate,
transcript quote, peer, or KPI. Quotes must remain short and verbatim from their
cited source.

The briefing should state: event scope; prior-quarter baseline; management
guidance; cited consensus expectations; three to five decision-relevant KPIs;
bull/base/bear thresholds; valuation and price context; material risks; and an
evidence appendix. A requested chart or report file is created through
`$VESTRY_OUTPUTS_DIR` and exposed with `$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads with exact
`tool_search` + `use_tool`. Pass only needed current-turn
`{name, selection, evidence_ref}` inputs (choose `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result) to `analysis_exec`, load typed values with
`$VESTRY_DATA_DIR`, and publish derived values with `$VESTRY_RESULTS_PATH`, including
unit, currency, precision, rounding, and comparison scope. The runtime binds the
complete inherited data manifest and execution receipt explicitly. Continue running work with
`analysis_write`. Never install packages,
write to arbitrary paths, or call external providers from
Python.
