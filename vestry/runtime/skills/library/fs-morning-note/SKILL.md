---
name: fs-morning-note
display_name: Morning note
domain: finance
version: "6"
priority: 52
description: "Produce a concise, timestamped public-markets morning note from cited overnight events, canonical market reads, and traceable calculations."
when_to_use: "Use for a pre-market briefing, coverage-universe overnight summary, earnings quick take, catalyst calendar, or documented trade-watch list."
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
Use `vql_query` metrics from source references for earnings beat/miss arithmetic, guidance midpoint
comparisons, price moves, sector-relative performance, and ranked materiality.
Never infer a live pre-market price, consensus value, rating change, or event
time from stale or undated material.

If there is no material supported
development, say so. This Skill creates the note; it does not send email,
publish to Slack, or update a research system.
