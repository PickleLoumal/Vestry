---
name: inv-portfolio-review
display_name: Portfolio review
version: "2"
priority: 58
description: "Review an investment portfolio's performance, allocation, concentration, diversification, and rebalancing choices from explicit holdings and market evidence."
when_to_use: "Use for portfolio performance, allocation, benchmark comparison, risk metrics, concentration, overlap, tax-lot-aware scenarios, or rebalancing analysis."
allowed_tools:
  - quant_get_balance
  - quant_account_snapshot
  - goal_portfolio_read
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Portfolio review

## Required domain method

Read [domain-method.md](domain-method.md) before reviewing a portfolio. It is
mandatory and owns holdings and cash-flow scope, performance and risk formulas,
reconciliation, optimization limits, and evidence-bearing output.

Confirm the valuation date, holdings and cash, quantities or weights, cost
basis and cash flows when relevant, account tax status, reporting currency,
benchmark, target allocation, risk tolerance, horizon, liquidity needs, and
constraints. Use `quant_account_snapshot` only for a specifically selected
account's balance and metadata; it is not a holdings feed. Use
`quant_get_balance` and `goal_portfolio_read` only when overall balance-sheet or
goal context is requested. If holdings, lots, fees, or cash flows are absent,
ask for them and mark the affected analysis unavailable rather than inferring
them from transactions.

Use `market_quote_history` for aligned security and benchmark prices,
`market_fx_rates` for dated conversions, `market_macro_indicators` for a cited
risk-free or macro premise, and `web_search` for issuer, fund, index, fee,
distribution, and classification facts. Preserve corporate actions, price
currency, total-return versus price-return semantics, benchmark methodology,
and observation calendars.

Use `analysis_exec` for positions and weights, time- or money-weighted return as
supported by the inputs, contribution, allocation drift, volatility, beta,
tracking error, drawdowns, Sharpe/Sortino/Calmar ratios, correlation, overlap,
factor or sector exposures, income projections, fees, and rebalancing
scenarios. Do not claim tax-lot effects, realized gains, or implementable trades
without the exact lots, jurisdiction, restrictions, and user assumptions.

Return scope and data quality, portfolio snapshot, performance scorecard,
allocation and concentration, holdings contributions, risk and diversification,
goal alignment, scenario-based rebalance choices, trade-offs, monitoring
triggers, and evidence appendix. Recommendations are decision support, not
trade execution. Requested charts, tables, CSVs, or spreadsheets are sourced
analysis artifacts.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
must be `{name, selection, evidence_ref}`: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. Holdings, lots, targets, and constraints from
the user require current-turn evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains `{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source, currency, unit,
account, period, and scope semantics. Publish derived values with `$VESTRY_RESULTS_PATH`,
including unit, currency when applicable, precision, rounding, and comparison
scope. The runtime binds the complete inherited data manifest and execution
receipt automatically. Use any installed language or CLI that preserves the
required numerical semantics; Python `decimal` is a suitable default for exact
arithmetic.

Continue a `running` execution with `analysis_write`; use `analysis_write` with `terminate: true` only
when its result is no longer needed. Create files with `$VESTRY_OUTPUTS_DIR` and
expose requested files with `$VESTRY_RESULTS_PATH`. Never install packages, invoke
a shell or external application, access private storage, or call providers
from Python.
