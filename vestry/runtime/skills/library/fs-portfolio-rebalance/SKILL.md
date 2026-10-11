---
name: fs-portfolio-rebalance
display_name: Portfolio rebalance
domain: finance
version: "4"
priority: 80
description: "Analyze evidenced portfolio drift and produce a tax- and constraint-aware illustrative rebalance without executing trades."
when_to_use: "Use for allocation drift, rebalance sizing, cash-flow-aware trade illustrations, asset-location review, or before-and-after exposure analysis."
allowed_tools:
  - ledger_accounts_read
  - ledger_transactions_query
  - quant_account_snapshot
  - quant_get_balance
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Portfolio rebalance

Confirm household or portfolio scope, as-of time, reporting currency, complete
holdings and cash, account types, target allocation and rebalance bands, tax
lots and cost basis when relevant, expected cash flows, restrictions, minimum
trade sizes, transaction costs, and tax jurisdiction. Use canonical account and
ledger reads only for facts Vestry actually owns. If holdings, lots, targets,
or restrictions are absent, request them as user evidence rather than infer
them from account balances.

Use market_quote_history for dated security prices, market_fx_rates for explicit
currency conversion, and web_search for current official fund, security, and
tax-rule facts when needed. Never treat a fund name as proof of exposure or a
generic tax rule as household-specific advice.

Use analysis_exec to reconcile total portfolio value, map holdings to evidenced
asset classes, calculate current weights and drift, identify breached bands,
allocate contributions or withdrawals, and solve an illustrative trade set
under the stated account, tax, lot, restriction, and cost constraints. Compare
pre/post allocation, concentration, realized gain/loss, fees, and residual
drift. Preserve whole-share, fractional-share, and currency rules. Do not
fabricate lots, prices, correlations, or wash-sale clearance.

Return data completeness, drift table, constraint summary, proposed trade
illustration, tax and wash-sale review items, before/after allocation, costs,
residual exceptions, and assumptions. Vestry has no securities-trading write
tool: do not place trades or describe the illustration as executed. If
requested, create a new CSV or workbook artifact for review.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
