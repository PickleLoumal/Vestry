---
name: fs-earnings-analysis
display_name: Earnings analysis
domain: finance
version: "4"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
