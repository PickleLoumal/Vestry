---
name: pf-savings-goals
display_name: Savings goals
version: "6"
priority: 80
description: "Plan and stress-test evidence-backed savings goals, contribution paths, timelines, and trade-offs without mutating the user's ledger."
when_to_use: "Use for required savings, goal readiness, education funding, down payments, retirement accumulation targets, goal prioritization, or what-if contribution scenarios."
allowed_tools:
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - goal_portfolio_read
  - ledger_accounts_read
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Savings goals

Select the method for the requested decision. A savings-rate gap needs scoped
income, expense and the target rate; a funding plan needs goal purpose, target
amount/date, current funding, contribution timing and constraints. Read only the
canonical facts required by that calculation. Ask for a missing material choice
instead of inventing it. Use `market_fx_rates` only for a cross-currency goal and
`market_macro_indicators` only for a dated observation the scenario requires.
Use `web_search` for current contribution limits, tax rules, education costs, or
other open-world assumptions, preferring government and primary sources.

## Savings-rate adjustments

Answer the requested recorded-data calculation first. Treat the observed income
and spending as a stated scenario baseline for the future window, not a claim
about future receipts. A record-completeness review is a separate sensitivity;
without evidence of omissions it does not replace the requested action ranking.

Rank expense categories by their measured amounts. A category identifies where
money was recorded, not which future payments can be cancelled or which goal
they serve. Prioritize reviewing the largest relevant categories; conditional
cuts illustrate the required scale until commitments and choices are known.
A future goal does not establish the purpose of past similarly named spending.

For Vestry savings-rate targets, use recorded income `I`, expense `E` and target
ratio `r` for the same period. The constraint is `E - cut = (I + raise) * (1 - r)`.
With income held fixed, `cut = E - I * (1 - r)`; with spending held fixed,
`raise = E / (1 - r) - I`. For a chosen cut, the remaining income increase is
`raise = (E - cut) / (1 - r) - I`. A cut and a raise of equal size do not have
equal effects on the savings rate because income is also the denominator.
Calculate each path's final income, expense and savings rate together. Present
the computed references with their assumptions; symbolic formulas explain the
method without retyping amounts or percentages from the resulting table.

## Funding-plan workflow

1. Reconcile the goal currency, as-of date, starting balance, contribution timing,
   and whether amounts are nominal or real.
2. Separate canonical facts, current-turn user assumptions, cited external rules,
   and model choices. Never turn a benchmark into a fact about the user.
3. Use `analysis_exec` to calculate inflation-adjusted targets, future value,
   required periodic savings, time to goal, contribution step-ups, employer
   matches, real/nominal returns, and deterministic or seeded stochastic paths.
4. Stress return, inflation, timing, income interruption, one-time contributions,
   and competing-goal allocations. Show the shortfall, required adjustment, and
   the conditions under which the plan succeeds or fails.
5. Prioritize liquidity and binding obligations before flexible goals. Treat tax,
   education-aid, retirement, and product rules as jurisdiction-specific and
   dated; if they cannot be verified, mark them unavailable and model an explicit
   user-approved assumption instead.

Useful formulas include the future value of a lump sum plus an annuity, the
sinking-fund payment, real return, inflation-adjusted target, and time-to-goal.
Handle zero rates, immediate deadlines, already-funded goals, negative cash flow,
and infeasible contribution paths explicitly. Do not imply that a modeled return
is guaranteed.

## Output

For a full goal plan, present current funding, target and date, modeled
contributions, shortfall or surplus and milestones. For a narrower calculation,
present the requested paths and the assumptions that drive them. Add adverse or
favorable paths and competing-goal trade-offs only when they change the decision.
Describe the next adjustment and the facts needed to judge its feasibility.
A requested chart or table file may be
created only in the analysis workspace with `$VESTRY_OUTPUTS_DIR` and exposed with
`$VESTRY_RESULTS_PATH`.

This skill is read-only. Creating or changing a goal, account binding, transfer,
or funding instruction requires the dedicated proposal/write boundary after the
user explicitly requests that action.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
