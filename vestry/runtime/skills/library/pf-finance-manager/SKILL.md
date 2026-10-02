---
name: pf-finance-manager
display_name: Finance manager
version: "8"
priority: 80
description: "Analyze verified household transactions, cash flow, balances, budgets, and recurring obligations with composable Python analysis."
when_to_use: "Use for spending patterns, budgets, savings, reports, visualizations, or personalized household finance analysis."
allowed_tools:
  - ledger_transactions_query
  - ledger_accounts_read
  - ledger_subscriptions_read
  - ledger_upcoming_payments_read
  - ledger_card_statement_read
  - ledger_merchant_spending_summary
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - quant_get_balance
  - budget_get_plan
  - budget_analyze_execution
  - analysis_exec
  - analysis_write
---

# Finance manager

Before applying this Skill, call `Skill` again with
`{"skill":"pf-finance-manager","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Choose the narrowest canonical read for each fact. Use raw transaction or merchant
aggregates when the question needs a custom grouping; use stable canonical metrics
when the product already owns the definition. Do not parse private database files
or rerun import pipelines from this skill.

Use `analysis_exec` for custom categorization summaries, comparisons, scenarios,
tables, and charts. Preserve currency and period scope; never sum mixed currencies
without cited FX inputs. Keep recommendations distinct from observed facts, and use
proposal/write tools only when the user asks to change state. No bundled scripts,
sample files, or alternate report generator are part of this workflow.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, publication, and citations. Keep money arithmetic exact
(e.g. Decimal or integer minor units). Analysis does not authorize importing or
changing the ledger. Never access private storage or external providers from
analysis code.
