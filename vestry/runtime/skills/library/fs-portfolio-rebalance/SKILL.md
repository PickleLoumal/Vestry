---
name: fs-portfolio-rebalance
display_name: Portfolio rebalance
version: "2"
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

Resolve searchable reads by exact name with tool_search and use_tool. Pass only
needed current-turn {name, selection, evidence_ref} inputs to analysis_exec:
value for one canonical quantity or literal, record for its complete evidence
row, or result for the full immutable tool result. In Python read
$VESTRY_DATA_DIR and inspect anchor. Publish derived values through
publish a value in `$VESTRY_RESULTS_PATH` with unit, currency where applicable, precision, rounding, and
scope_relation="comparison" for genuine cross-observation comparisons. The
runtime binds the complete inherited data manifest and execution receipt explicitly.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create files only through $VESTRY_OUTPUTS_DIR and expose them with `$VESTRY_RESULTS_PATH`.
Do not depend on runtime package installation or access a brokerage or private storage,
or call an external provider from Python.
