---
name: fs-catalyst-calendar
display_name: Catalyst calendar
domain: finance
version: "3"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
