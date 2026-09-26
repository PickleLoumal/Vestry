---
name: fs-catalyst-calendar
display_name: Catalyst calendar
version: "2"
priority: 52
description: "Build a sourced, time-zone-aware calendar of company, industry, regulatory, and macro catalysts for a defined coverage universe."
when_to_use: "Use for upcoming catalysts, earnings and conference calendars, regulatory decisions, product milestones, macro events, or weekly event previews."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Catalyst calendar

Confirm the coverage universe, start/end dates, user timezone, event types, and
materiality criteria. Use `web_search` to gather issuer calendars and releases,
regulator and government schedules, exchange notices, official conference
pages, and other primary event sources. Record source publication time, event
time and timezone, confirmation status, affected entity, event type, and the
exact premise for expected impact. A tentative or third-party date must remain
clearly tentative.

Cover relevant earnings, investor days, shareholder meetings, launches,
regulatory decisions, transaction milestones, debt events, industry releases,
conferences, and macro announcements. Use `market_macro_indicators` only for a
dated macro observation and `market_quote_history` only when historical event
reaction or current price context is requested. Do not infer private calendars,
insider windows, consensus estimates, or portfolio positioning from missing
data.

Use `analysis_exec` to normalize timestamps, de-duplicate events, group by
company/week/type, rank transparent impact factors, calculate intervals, and
produce the calendar and weekly preview. Return a dated calendar table,
high-impact watchlist, this-week/next-week preview, uncertainties, and source
appendix. When requested, generate a CSV, spreadsheet, chart, or `.ics` file in
the owned analysis workspace. An `.ics` artifact is the portable calendar
output; the Skill does not perform external calendar writes.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
object must be `{name, selection, evidence_ref}`: choose `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. User-supplied events, positions,
and ranking assumptions must use current-turn evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains
`{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source,
scope, and time semantics. Publish derived values with `$VESTRY_RESULTS_PATH`, including
unit, currency when applicable, precision, rounding, and comparison scope. Do
not declare input IDs; the runtime binds the complete inherited data manifest and execution receipt automatically.

If execution returns `running`, continue it with `analysis_write`. Use
`analysis_write` with `terminate: true` only when the result is no longer needed. Create files only
with `$VESTRY_OUTPUTS_DIR` and expose requested files with `$VESTRY_RESULTS_PATH`. Never
install packages, use external application, access private
storage, or call providers from Python.
