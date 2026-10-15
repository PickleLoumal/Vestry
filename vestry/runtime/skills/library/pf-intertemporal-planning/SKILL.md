---
name: pf-intertemporal-planning
display_name: Life-cycle consumption
domain: personal_finance
version: "1"
priority: 81
description: "Apply Hall's 1978 life-cycle/permanent-income model, its calculation methods and empirical tests to consumption and income decisions."
when_to_use: "Forward-looking consumption and income decisions, lifetime resources, and tests of the life-cycle/permanent-income hypothesis."
allowed_tools:
  - Skill
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - ledger_accounts_read
  - ledger_upcoming_payments_read
  - goal_portfolio_read
  - goal_definition_read
  - goal_factor_catalog_read
  - budget_get_plan
  - budget_history_read
  - market_fx_rates
  - web_search
  - web_fetch
  - analysis_exec
---

# Life-cycle consumption

Use Hall (1978) to analyze how expected lifetime resources determine consumption
and how new information changes it. Follow the paper's model, corollaries,
tests and interpretation in their original order.

Load the relevant companion with this Skill's `resource` parameter:

- `consumption-models.md`: objective, resource constraint, Euler condition,
  quadratic utility, constant-elasticity utility and the small-change approximation.
- `wealth-and-income.md`: assets, human capital, income-expectation revisions,
  total wealth and the modified annuity calculation.
- `empirical-tests.md`: liquidity-constrained and distributed-lag alternatives,
  estimation, lag tests, stock-price tests, and forecasting/policy conclusions.
- `sources.md`: original paper and page-level coverage.

Use Vestry's canonical reads for financial inputs and `analysis_exec` for the
chosen calculation, following the shared Evidence authoring contract.
For a requested Goal or budget change, use `goal-builder` or `budget-reallocation`.

Write inline symbols as `$c_t$` and displayed equations between standalone
`$$` lines, with a blank line before and after the block. Explain the symbols
in the user's language.
