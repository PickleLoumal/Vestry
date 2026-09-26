---
name: fs-equity-research
display_name: Equity research
version: "2"
priority: 64
description: "Build a sourced public-equity research snapshot from filings, issuer materials, canonical prices, and transparent analysis."
when_to_use: "Use for a company research note, thesis update, earnings and estimate context, peer comparison, catalysts, risks, or valuation snapshot."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Equity research

Confirm company/security, as-of date, horizon, currency, and decision question.
Use `web_search` for primary filings, issuer materials, management guidance,
ownership, events, and explicitly dated external expectations. Use
`market_quote_history` for aligned price history, `market_fx_rates` for explicit
cross-currency normalization, and `market_macro_indicators` only for a named
current macro exposure. Never claim access to private consensus or fundamentals.

Use `analysis_exec` for historical trends, operating KPIs, estimate bridges,
peer comparisons, returns, valuation ranges, and sensitivities. Reconcile fiscal
calendars, reported versus adjusted metrics, currency, units, share counts, and
common price dates. Missing consensus or company facts remain unavailable.

Return business and industry context, what changed, thesis and counter-thesis,
financial/operating evidence, valuation, catalysts, risks, monitoring KPIs, and
an evidence appendix. Distinguish sourced fact, management claim, external
expectation, user assumption, and analytical conclusion.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads with
exact `tool_search` + `use_tool`. Pass required
`{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value`
for one canonical quantity or literal, `record` for its complete evidence row,
or `result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor` for canonical semantics. Publish
derived results with `$VESTRY_RESULTS_PATH`, including unit, currency when applicable,
precision, rounding, and comparison scope. The runtime binds the complete
complete inherited data manifest and execution receipt explicitly. Continue running work with `analysis_write`. Files use
`$VESTRY_OUTPUTS_DIR` and `$VESTRY_RESULTS_PATH`. Never install packages, use external network access,
access private storage, or call external providers from Python.
