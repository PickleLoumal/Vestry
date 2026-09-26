---
name: lb-asset-allocation
display_name: Asset allocation
version: "2"
priority: 46
description: "Compare portfolio allocations and risk frameworks from user-authorized holdings and verified market observations."
when_to_use: "Use for asset allocation, efficient frontier, risk parity, Black-Litterman, or portfolio diversification questions."
allowed_tools:
  - ledger_accounts_read
  - ledger_transactions_query
  - market_quote_history
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Asset allocation

## Required domain method

Read [domain-method.md](domain-method.md) before comparing or constructing an
allocation. It is mandatory and owns framework selection, portfolio formulas,
reconciliation, estimation limits, scenarios, and evidence-bearing output.

Read only holdings or cash flows that Vestry can verify. If security-level
positions, cost bases, constraints, or target weights are not available from
canonical reads, request them from the user instead of inferring them. Fetch one
common market-history window for all named assets and macro observations only
when they are material to the requested framework.

Use `analysis_exec` for weights, return/covariance matrices, diversification,
risk contributions, efficient-frontier exploration, or scenario comparison.
Treat outputs as analysis, not an official portfolio metric or trade command.
State assumptions, estimation window, currency, and constraints beside results.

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
