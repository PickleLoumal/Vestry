---
name: pf-savings-goals
display_name: Savings goals
domain: personal_finance
version: "16"
priority: 80
description: "Plan and stress-test evidence-backed savings goals, contribution paths, timelines, and trade-offs for the user's personal ledger."
when_to_use: "Savings-rate targets and goal funding."
allowed_tools:
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - goal_portfolio_read
  - ledger_accounts_read
  - market_fx_rates
  - analysis_exec
  - analysis_write
---

# Savings goals

Choose the method that answers the user's financial decision. Read its companion
with this Skill's `resource` parameter:

- `funding-plan.md`: accumulation targets, contribution plans and funding choices.
- `savings-rate.md`: a requested savings-rate target or income/spending adjustment.

Read both when both questions matter. Calculations in one method do not prescribe
the Goal's tracking factors. Follow the shared analysis and evidence contracts;
use `goal-builder` for changes through the existing approval workflow.
