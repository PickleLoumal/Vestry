---
name: fs-morning-note
display_name: Morning note
version: "2"
priority: 52
description: "Produce a concise, timestamped public-markets morning note from cited overnight events, canonical market reads, and traceable calculations."
when_to_use: "Use for a pre-market briefing, coverage-universe overnight summary, earnings quick take, catalyst calendar, or documented trade-watch list."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Morning note

Confirm the coverage universe, sector and geography, market session, reporting
timezone, information cutoff, audience, existing views if any, and maximum
length. Use web_search for overnight issuer releases, filings, regulator and
exchange notices, scheduled events, and material news. Prefer primary sources;
label rumors and third-party interpretation as such. Every event and price
observation must carry its publication or observation time.

Use market_quote_history for one aligned window covering relevant closes and
pre-market observations the tool actually provides. Use market_fx_rates and
market_macro_indicators only for evidenced cross-currency and macro context.
Use analysis_exec for earnings beat/miss arithmetic, guidance midpoint
comparisons, price moves, sector-relative performance, and ranked materiality.
Never infer a live pre-market price, consensus value, rating change, or event
time from stale or undated material.

Lead with the most consequential supported development. Then provide concise
company and sector items, today's dated catalysts, evidenced quick-take tables,
and watch items with the condition that would confirm or refute each view.
Separate source facts from interpretation. If there is no material supported
development, say so. This Skill creates the note; it does not send email,
publish to Slack, or update a research system.

## Analysis contract

Resolve searchable reads with exact tool_search and use_tool addressing. Pass
only required current-turn {name, selection, evidence_ref} inputs to
analysis_exec. Use value for one canonical quantity or literal, record for its
complete evidence row, and result for the full immutable tool result. In Python
read $VESTRY_DATA_DIR and inspect anchor. Publish derived surprises,
returns, rankings, and comparisons with publish a value in `$VESTRY_RESULTS_PATH`, including unit, currency
when applicable, precision, rounding, and scope_relation="comparison" for
genuine cross-observation comparisons. The runtime binds the complete inherited data manifest and execution receipt
automatically.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create a requested note artifact only through
$VESTRY_OUTPUTS_DIR and expose it with `$VESTRY_RESULTS_PATH`. Never install packages,
use external application, access a private news or research
system, or call providers from Python.
