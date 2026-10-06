---
name: pf-savings-goals
display_name: Savings goals
version: "14"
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

For a savings-rate calculation, use the method below with scoped income, expense
and the requested target. Read only missing inputs; explicit scenario inputs need
no historical counterpart. For a goal-funding plan, read `funding-plan.md` with
this Skill's `resource` parameter.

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
The rate is undefined when income is zero; reducing expenses alone cannot make
that denominator positive. Report the cash shortfall and the requested income
threshold instead of computing a percentage for that scenario.
With income held fixed, `cut = E - I * (1 - r)`; with spending held fixed,
`raise = E / (1 - r) - I`. For a chosen cut, the remaining income increase is
`raise = (E - cut) / (1 - r) - I`. A cut and a raise of equal size do not have
equal effects on the savings rate because income is also the denominator.
If the required adjustment is zero or negative, report no required adjustment
and show the positive headroom separately. A chosen optional cut remains optional.
Keep the user's objective fixed: do not invent a stricter target because the
requested rate is already met. A fixed cash-surplus target `S` is a different
constraint, `I + raise - (E - cut) = S`; its remaining income increase is
`S + E - cut - I`, without dividing by `1 - r`.

Use the requested target and baseline. Do not read historical goals or extra
comparison periods when the question supplies them. If no cut is needed, the
expense-only solution leaves expenses unchanged. Spending up to the limit is
headroom, not a replacement solution or a recommendation to spend more.

Follow the shared analysis and evidence contracts. A proposal changes a goal only
through the existing approval workflow.
