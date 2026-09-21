---
name: fs-investment-proposal
display_name: Investment proposal
version: "2"
priority: 52
description: "Create a personalized, evidence-backed investment-strategy proposal with transparent allocation, costs, risks, scenarios, and suitability gaps."
when_to_use: "Use for a prospective-client strategy proposal, current-versus-proposed portfolio comparison, fee illustration, or transition analysis."
allowed_tools:
  - ledger_accounts_read
  - ledger_transactions_query
  - budget_get_plan
  - goal_definition_read
  - goal_portfolio_read
  - quant_account_snapshot
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_expenses
  - quant_get_income
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Investment proposal

Confirm the prospect or household, as-of date, reporting currency, goals,
horizon, liquidity needs, risk capacity and tolerance, account and tax
constraints, restrictions, current holdings if supplied, fee schedule, firm
facts, and governing compliance standard. Use canonical Ledger, Quant, Budget,
and Goal reads only for facts actually held by Vestry. Treat firm capabilities,
fees, questionnaire results, outside accounts, and prospect statements as user
evidence; never invent them.

Use web_search for current regulatory disclosures, public fund facts, and
benchmark context when required, preferring official sources. Use market reads
for evidenced price, FX, and macro observations. A proposed vehicle needs an
identified security, dated source, costs, liquidity, and material risks before
it appears as more than an illustrative placeholder.

Use analysis_exec to normalize the current portfolio when complete, calculate
allocation and concentration, map an explicit proposed allocation to goals and
constraints, estimate all-in fees, compare current and proposed exposures, and
run clearly labeled deterministic or probabilistic scenarios. State return,
volatility, correlation, tax, inflation, and withdrawal assumptions. Do not
manufacture a probability of success, historical performance, or industry fee
comparison from missing evidence.

Return the client's stated needs, data-completeness statement, current position,
proposed strategy and rationale, vehicle and asset-location considerations,
costs, scenario outcomes, risks, transition constraints, disclosures, and next
steps. This Skill prepares analysis; it cannot execute trades or transfer
assets. If requested, generate a new Markdown, HTML, workbook, or chart artifact
without controlling an external application.

## Analysis contract

Resolve searchable reads by exact name with tool_search and call them via
use_tool. Pass required current-turn {name, selection, evidence_ref} inputs
to analysis_exec, using value for one canonical quantity or literal,
record for its complete evidence row, or result for the full immutable tool
result. Read $VESTRY_DATA_DIR and inspect anchor in Python. Publish
derived allocations, fees, risks, and scenario comparisons with publish a value in `$VESTRY_RESULTS_PATH`,
including unit, currency where applicable, precision, rounding, and
scope_relation="comparison" for genuine cross-observation comparisons. The
runtime binds the complete inherited data manifest and execution receipt explicitly.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create files only through $VESTRY_OUTPUTS_DIR and expose them
with `$VESTRY_RESULTS_PATH`. Never install packages, use external
application, access private storage, or call an external provider from Python.
