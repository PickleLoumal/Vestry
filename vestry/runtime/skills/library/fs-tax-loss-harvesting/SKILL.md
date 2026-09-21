---
name: fs-tax-loss-harvesting
display_name: Tax-loss harvesting
version: "2"
priority: 80
description: "Identify evidence-backed tax-loss harvesting candidates, model tax and exposure trade-offs, and document wash-sale review windows without executing trades."
when_to_use: "Use for unrealized-loss review, gain/loss budgeting, wash-sale screening, replacement-exposure analysis, or year-round tax-aware portfolio planning."
allowed_tools:
  - ledger_accounts_read
  - ledger_transactions_query
  - quant_account_snapshot
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Tax-loss harvesting

Confirm tax jurisdiction and year, filing context, household and account scope,
complete taxable holdings and tax lots, purchase and sale history across every
relevant account, realized gains and losses, carryforwards, current prices,
fees, restrictions, and tax rates. Canonical Vestry reads may supply account or
transaction facts they actually own; they do not prove a complete brokerage
lot book. Missing household accounts, lots, elections, or reinvestment activity
make wash-sale clearance unavailable.

Use web_search for current official tax rules and effective dates, preferring
the responsible tax authority. Use market_quote_history for dated security
prices and market_fx_rates for explicit currency conversion. Do not state that
two securities are not substantially identical, that a loss is deductible, or
that a statutory limit applies without current jurisdiction-specific evidence.

Use analysis_exec to reconcile quantities and basis, calculate unrealized and
realized gains/losses by tax character, rank candidates under an explicit
benefit-versus-cost policy, construct lookback and forward review windows,
identify evidenced repurchases or reinvestments, and compare replacement
exposure and tracking risk when sufficient data exist. Estimated tax benefit
must show the rate and offset assumptions; keep deferred tax, economic loss,
fees, spread, and future basis effects separate.

Return data completeness, candidate lots, gain/loss budget, wash-sale review
flags, illustrative replacement analysis, estimated benefit and costs,
calendar windows, and questions for a qualified tax professional. This Skill
does not execute trades or determine legal tax treatment. If requested, create
a new CSV or workbook artifact for review.

## Analysis contract

Resolve searchable reads with exact tool_search and use_tool addressing. Pass
only required current-turn {name, selection, evidence_ref} inputs to
analysis_exec, choosing value for one canonical quantity or literal, record for
its complete evidence row, or result for the full immutable tool result. Read
$VESTRY_DATA_DIR and inspect anchor. Publish derived loss amounts,
rates, window counts, estimated benefits, costs, and comparisons through
publish a value in `$VESTRY_RESULTS_PATH` with unit, currency where applicable, precision, rounding, and
scope_relation="comparison" for genuine cross-observation comparisons. The
runtime binds the complete inherited data manifest and execution receipt explicitly.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create files only through $VESTRY_OUTPUTS_DIR and expose them with `$VESTRY_RESULTS_PATH`. Never
install packages, access a brokerage or private storage, or
call external providers from Python.
