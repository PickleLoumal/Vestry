---
name: data-public-company-facts
display_name: Public company facts
version: "2"
priority: 44
description: "Research public-company fundamentals, earnings, dividends, options context, and analyst claims from citable sources."
when_to_use: "Use for public-company facts beyond canonical quote and price history, including fundamentals, earnings, dividends, or analyst expectations."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Public company facts

Use `market_quote_history` for all current and historical prices. Use
`web_search` for fundamentals and event data, preferring issuer filings,
investor-relations releases, exchanges, and regulators. A search result or
aggregator snippet is not a substitute for the underlying dated source when a
primary source is available.

Use `analysis_exec` for any arithmetic across the sourced observations. Do not
call a market-data provider from Python; this skill is a research workflow, not
a second connector.

## Execution boundary

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
reads by exact name with `tool_search`, invoke them through `use_tool`, and pass
only needed current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result. read each
input with `$VESTRY_DATA_DIR`; publish answerable results with
`$VESTRY_RESULTS_PATH` including unit, currency when applicable, precision, rounding, and
`scope_relation="comparison"` for intentional cross-scope work. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue a running
execution with `analysis_write`.

If a required observation is unavailable, say so and narrow the conclusion.
Never substitute an uncited value, a stale profile claim, or a model estimate.
