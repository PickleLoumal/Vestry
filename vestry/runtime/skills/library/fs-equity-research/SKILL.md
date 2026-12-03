---
name: fs-equity-research
display_name: Equity research
domain: finance
version: "5"
priority: 64
description: "Build a sourced public-equity research snapshot from filings, issuer materials, canonical prices, and transparent analysis."
when_to_use: "Use for a company research note, thesis update, earnings and estimate context, peer comparison, catalysts, risks, or valuation snapshot."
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

# Equity research

Confirm company/security, as-of date, horizon, currency, and decision question.
Use `web_search` for primary filings, issuer materials, management guidance,
ownership, events, and explicitly dated external expectations. Use
`market_quote_history` for aligned price history, `market_fx_rates` for explicit
cross-currency normalization, and `market_macro_indicators` only for a named
current macro exposure. Never claim access to private consensus or fundamentals.

Use `vql_query` metrics from source references for historical trends, operating KPIs, estimate bridges,
peer comparisons, returns, valuation ranges, and sensitivities. Reconcile fiscal
calendars, reported versus adjusted metrics, currency, units, share counts, and
common price dates. Missing consensus or company facts remain unavailable.

Distinguish sourced fact, management claim, external
expectation, user assumption, and analytical conclusion.
