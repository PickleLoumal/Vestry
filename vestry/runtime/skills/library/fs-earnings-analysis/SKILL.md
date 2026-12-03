---
name: fs-earnings-analysis
display_name: Earnings analysis
domain: finance
version: "6"
priority: 52
description: "Analyze a completed public-company earnings event against cited guidance and expectations, then update the thesis, forecasts, valuation, and risks."
when_to_use: "Use for quarterly results, post-earnings updates, beat/miss analysis, guidance changes, estimate bridges, KPI review, or thesis updates."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Earnings analysis

## Required domain resources

Read `domain-method.md` and `references/workflow.md` for the event analysis.
`references/report-structure.md` discusses interpretation;
`references/best-practices.md` covers event and calculation integrity.

Confirm company/security, reported fiscal period, event date, as-of date, and
comparison baseline. Use `web_search` to obtain the exact earnings release,
filing, investor materials, management remarks or transcript, prior guidance,
and any dated pre-event expectation the user wants compared. Prefer issuer and
regulator sources. Verify all documents cover the same event.

Use `market_quote_history` for one aligned pre/post-event price window. Use
`vql_query` metrics from source references for beat/miss arithmetic, growth, margins, KPI bridges, guidance
midpoints, forecast changes, valuation effects, peer reactions, and scenario
sensitivities. Reconcile reported versus adjusted definitions, currency, fiscal
calendar, diluted shares, and expectation publication time. If pre-event
expectations are unavailable, do not manufacture beat/miss claims.

Keep short verbatim
quotes within source limits; label synthesis as analysis. A requested supported
HTML, CSV, chart, or spreadsheet artifact uses the analysis artifact APIs.
