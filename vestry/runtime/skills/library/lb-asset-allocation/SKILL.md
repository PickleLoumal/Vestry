---
name: lb-asset-allocation
display_name: Asset allocation
domain: investing
version: "4"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
