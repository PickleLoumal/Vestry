---
name: fs-financial-plan
display_name: Financial plan
domain: finance
version: "4"
priority: 80
description: "Build an evidence-backed household financial plan from canonical ledger, budget, goal, and market reads with transparent Python projections."
when_to_use: "Use for comprehensive planning, retirement or education funding, cash-flow projections, goal trade-offs, insurance gaps, and plan reviews."
allowed_tools:
  - ledger_accounts_read
  - ledger_transactions_query
  - ledger_card_statement_read
  - ledger_subscriptions_read
  - ledger_upcoming_payments_read
  - budget_get_plan
  - budget_history_read
  - goal_definition_read
  - goal_factor_catalog_read
  - goal_health_series_read
  - goal_portfolio_read
  - quant_account_snapshot
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_expenses
  - quant_get_income
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Financial plan

Establish one household scope: actor and ledger, as-of date, timezone,
reporting currency, planning horizon, included people and accounts, tax
jurisdiction, goals, and transaction exclusions. Use canonical Ledger, Quant,
Budget, and Goal reads for recorded facts. Resolve searchable reads by exact
name with `tool_search` and invoke them through `use_tool`. Never turn a missing
account, benefit estimate, insurance policy, tax rule, or estate document into
zero or assume the ledger is the complete household balance sheet.

Use `web_search` for current laws, tax limits, benefit rules, and public market
assumptions when required, preferring official sources and recording their
effective dates. Treat user-supplied ages, future income, spending changes,
returns, inflation, longevity, benefits, education costs, insurance coverage,
and estate facts as explicit assumptions or user evidence.

Use `analysis_exec` to construct annual cash flows, accumulation and
distribution schedules, goal-funding paths, debt and benefit schedules,
deterministic sensitivities, and—only with fully stated distributions and
methodology—probabilistic simulations. Reconcile starting balances and the
first projected period to canonical reads. Keep nominal versus real, pre-tax
versus after-tax, and current versus future currency values distinct. No
probability of success, sustainable spending claim, or recommendation is valid
without its assumptions and calculation basis.

Return scope and data completeness first, then current position, base plan,
goal results, explicit alternative scenarios, major risks, prioritized actions,
and items requiring a licensed tax, legal, insurance, or investment
professional. If requested, generate a sourced Markdown, HTML, table, or chart
artifact without controlling an external application.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
