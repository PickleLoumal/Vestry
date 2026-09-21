---
name: fs-funding-digest
display_name: Funding digest
version: "2"
priority: 52
description: "Produce a sourced digest of recent funding and capital-markets events for user-named companies or sectors."
when_to_use: "Use for a weekly funding recap, deal-flow digest, financing-round summary, or capital-markets activity brief."
allowed_tools:
  - web_search
  - analysis_exec
  - analysis_write
---

# Funding digest

## Required domain resources

Read `domain-method.md` and `references/sector-seeds.md` in full before defining
the coverage universe, resolving company identities, or aggregating financing
events.

Ask for the period and coverage universe when they are not clear. Discover
companies and transactions with `web_search`, then verify each material event
against a primary announcement, regulatory filing, issuer release, or named
investor source. Capture company legal name, event type, announcement and close
dates when distinct, amount, currency, disclosed valuation or terms, investors,
and source URL. Do not infer undisclosed round economics, reuse a static sector
seed list, or treat an aggregator's estimate as reported fact.

Use `analysis_exec` to normalize currencies only from cited FX inputs supplied
to the execution, rank disclosed events, aggregate by sector or stage, and build
tables or charts. Keep announced, closed, rumored, and estimated events separate.
Any comparison must use a clear as-of date and disclose incomplete coverage.

Return a concise executive summary, the verified event table, notable patterns,
material data gaps, and a source appendix. For a requested portable one-page
artifact, generate an HTML, CSV, or chart file through `$VESTRY_OUTPUTS_DIR` with the
installed Python libraries and expose it with `$VESTRY_RESULTS_PATH`. Do not claim
a PowerPoint or private data-provider workflow that the runtime does not own.

## Analysis contract

Use only current Vestry tools. Pass required current-turn
`{name, selection, evidence_ref}` inputs (choose `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result) to `analysis_exec`, load typed values with
`$VESTRY_DATA_DIR`, and publish derived results through `$VESTRY_RESULTS_PATH`
with units, currency, precision, rounding, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue running work with
`analysis_write`. Do not depend on runtime package installation or access `/mnt`
resources, query private databases, or call external providers from Python.
