---
name: inv-earnings-call-analysis
display_name: Earnings call analysis
version: "2"
priority: 58
description: "Analyze an earnings call from cited transcripts, filings, prepared remarks, and Q&A, with reproducible comparisons and investment implications."
when_to_use: "Use for earnings-call transcripts, management tone, guidance changes, Q&A analysis, messaging shifts, or post-call thesis updates."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Earnings call analysis

## Required domain method

Read [domain-method.md](domain-method.md) before analyzing a call. It is
mandatory and owns event matching, transcript comparison, guidance arithmetic,
validation, interpretation limits, and evidence-bearing output.

Confirm the company, security, fiscal period, call date, publication date, and
the user's focus. Use `web_search` for the issuer transcript or webcast record,
earnings release, filing, investor materials, prior call, and any cited
expectation baseline. Prefer issuer, regulator, and exchange sources. Keep
prepared remarks distinct from Q&A, verify that every document covers the same
event, and do not claim a transcript is complete when only excerpts are
available.

Assess management confidence, specificity, consistency, changed language,
guidance, operating drivers, capital allocation, analyst concerns, evasions,
and newly disclosed risks. Support tone conclusions with short attributable
excerpts rather than keyword counts alone. Compare with the prior call only
when a comparable source is available. Use `market_quote_history` for an
aligned pre/post-call price window, `market_macro_indicators` only for a dated
macro premise, and `market_fx_rates` only for an explicit cited conversion.

Use `analysis_exec` for guidance midpoints, beat/miss arithmetic, growth and
margin bridges, repeated-theme counts, prior-period comparisons, estimate
changes, and scenario sensitivities. Reconcile reported versus adjusted
definitions, units, currency, fiscal calendars, and expectation timestamps.
Separate source facts, user assumptions, qualitative interpretation, and
derived results; do not invent consensus, scores, recommendations, or precise
sentiment from incomplete evidence.

Return call metadata, an executive readout, ranked themes, management-tone
assessment, guidance changes, Q&A insights, prior-call changes, thesis impact,
catalysts, risks, monitoring items, and an evidence appendix. If the user asks
for a structured report, table, chart, CSV, or spreadsheet, create one sourced
artifact in the owned analysis workspace.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
object must be `{name, selection, evidence_ref}`: choose `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Current user text, amounts, and
assumptions must use their current-turn evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains
`{schema_version, selection, data, anchor}`. Read only the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source,
unit, scope, and period semantics. Publish every answerable derived quantity
with `$VESTRY_RESULTS_PATH`, including unit, currency when applicable, precision,
rounding, and `scope_relation="comparison"` for cross-scope comparisons. Do not
declare input IDs; the runtime binds the complete inherited data manifest and execution receipt automatically.

If execution returns `running`, continue it with `analysis_write`. Use
`analysis_write` with `terminate: true` only when the result is no longer needed. Create files only
with `$VESTRY_OUTPUTS_DIR` and expose requested files with `$VESTRY_RESULTS_PATH`. Never
install packages, use external application, access private
storage, or call providers from Python.
