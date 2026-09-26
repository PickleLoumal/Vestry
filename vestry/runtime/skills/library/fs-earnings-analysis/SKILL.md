---
name: fs-earnings-analysis
display_name: Earnings analysis
version: "3"
priority: 52
description: "Analyze a completed public-company earnings event against cited guidance and expectations, then update the thesis, forecasts, valuation, and risks."
when_to_use: "Use for quarterly results, post-earnings updates, beat/miss analysis, guidance changes, estimate bridges, KPI review, or thesis updates."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Earnings analysis

## Required domain resources

Read `domain-method.md`, `references/workflow.md`,
`references/report-structure.md`, and `references/best-practices.md` in full
before completing a post-earnings analysis or report artifact.

Confirm company/security, reported fiscal period, event date, as-of date, and
comparison baseline. Use `web_search` to obtain the exact earnings release,
filing, investor materials, management remarks or transcript, prior guidance,
and any dated pre-event expectation the user wants compared. Prefer issuer and
regulator sources. Verify all documents cover the same event.

Use `market_quote_history` for one aligned pre/post-event price window. Use
`analysis_exec` for beat/miss arithmetic, growth, margins, KPI bridges, guidance
midpoints, forecast changes, valuation effects, peer reactions, and scenario
sensitivities. Reconcile reported versus adjusted definitions, currency, fiscal
calendar, diluted shares, and expectation publication time. If pre-event
expectations are unavailable, do not manufacture beat/miss claims.

Return the headline, reported results, expectation/guidance comparison, operating
drivers, management changes, revised scenarios, valuation, price reaction,
thesis impact, catalysts, risks, and evidence appendix. Keep short verbatim
quotes within source limits; label synthesis as analysis. A requested supported
HTML, CSV, chart, or spreadsheet artifact uses the analysis artifact APIs.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads with exact
`tool_search` + `use_tool`. Pass required current-turn
`{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value`
for one canonical quantity or literal, `record` for its complete evidence row,
or `result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor`. Publish derived results through
`$VESTRY_RESULTS_PATH` with unit, currency when applicable, precision, rounding, and
comparison scope. The runtime binds the complete inherited data manifest and execution receipt explicitly.
Continue running work with `analysis_write`; create files through `$VESTRY_OUTPUTS_DIR`
and expose them with `$VESTRY_RESULTS_PATH`. Never install packages, use external network access,
access private storage, or call providers from Python.
