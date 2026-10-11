---
name: pf-retirement
display_name: Retirement planning
domain: personal_finance
version: "3"
priority: 72
description: "Model evidence-backed retirement saving, spending, withdrawal, tax, and portfolio scenarios without mutating the user's source records."
when_to_use: "Use for retirement readiness, FIRE, target-date planning, withdrawal illustrations, pension or Social Security assumptions, and retirement cash-flow scenarios."
allowed_tools:
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - goal_portfolio_read
  - ledger_accounts_read
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Retirement planning

Before applying this Skill, call `Skill` again with
`{"skill":"pf-retirement","resource":"domain-method.md"}`. The companion
domain method is mandatory for method selection, calculations, validation, and
interpretation.

Start with the user's objective, jurisdiction, target dates, household members,
spending needs, existing assets/liabilities, contribution plan, pensions or
benefits, and risk constraints. Use canonical financial reads for Vestry-held
facts. Use `web_search` for current tax rules, contribution limits, benefit
rules, inflation or longevity research, preferring government and primary
sources. Use market reads only for dated observations the scenario requires.

Use `analysis_exec` for accumulation, real/nominal cash flows, tax-aware
withdrawal sequences, annuity or pension streams, safe-withdrawal illustrations,
sequence risk, deterministic or seeded stochastic scenarios, and sensitivities.
Keep reported facts, user assumptions, external rules, and model outputs
separate. Show ranges and failure conditions rather than one guaranteed result.

Do not write to a spreadsheet, account, goal, or portfolio from this skill.
State changes require the dedicated user-requested proposal/write boundary.
Retirement output is educational planning, not individualized legal, tax, or
investment advice.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
