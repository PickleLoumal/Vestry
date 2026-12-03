---
name: pf-retirement
display_name: Retirement planning
domain: personal_finance
version: "6"
priority: 72
description: "Model evidence-backed retirement saving, spending, withdrawal, tax, and portfolio scenarios without mutating the user's source records."
when_to_use: "Use for retirement readiness, FIRE, target-date planning, withdrawal illustrations, pension or Social Security assumptions, and retirement cash-flow scenarios."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - web_search
  - vql_query
  - vql_describe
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
benefits, and risk constraints. Read current balances, dated spending and cash flow with `vql_query`. Compute the
starting funding gap and contribution rates as VQL metrics. For fixed rates and equal periods,
use the native pv and fv expressions for accumulation and annuity values. Use `web_search` for current tax rules, contribution limits, benefit
rules, inflation or longevity research, preferring government and primary
sources. Use market reads only for dated observations the scenario requires.

Use `analysis_exec` for changing-rate or path-dependent cash flows, tax-aware
withdrawal sequences, annuity or pension streams, safe-withdrawal illustrations,
sequence risk, deterministic or seeded stochastic scenarios, and sensitivities.
Keep reported facts, user assumptions, external rules, and model outputs
separate. Show ranges and failure conditions rather than one guaranteed result.

Do not write to a spreadsheet, account, goal, or portfolio from this skill.
State changes require the dedicated user-requested proposal/write boundary.
