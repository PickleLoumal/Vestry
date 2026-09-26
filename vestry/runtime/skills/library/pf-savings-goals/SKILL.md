---
name: pf-savings-goals
display_name: Savings goals
version: "2"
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

Start with the goal purpose, target amount and currency, target date, current
funding, planned contributions, flexibility, priority, and risk constraints. Ask
for a missing material choice instead of inventing it. Read Vestry-held balances,
cash flow, income, expenses, accounts, and existing goals from their canonical
tools. Use `market_fx_rates` only for an explicit cross-currency goal and
`market_macro_indicators` only for a dated observation the scenario requires.
Use `web_search` for current contribution limits, tax rules, education costs, or
other open-world assumptions, preferring government and primary sources.

## Analysis workflow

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

Return a concise goal dashboard with current funding, target and date, modeled
contribution, funded ratio, expected shortfall or surplus, milestone dates, and
the assumptions that drive the result. Include base, adverse, and favorable
paths; competing-goal trade-offs; the smallest practical next adjustment; and
the key facts that remain unavailable. A requested chart or table file may be
created only in the analysis workspace with `$VESTRY_OUTPUTS_DIR` and exposed with
`$VESTRY_RESULTS_PATH`.

This skill is read-only. Creating or changing a goal, account binding, transfer,
or funding instruction requires the dedicated proposal/write boundary after the
user explicitly requests that action.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads with
exact `tool_search` and `use_tool`. Pass only required inputs shaped as
`{name, selection, evidence_ref}` to `analysis_exec`, choosing `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read each selected value with
`$VESTRY_DATA_DIR` and inspect `anchor` for its canonical semantics.
Publish every derived quantity with `$VESTRY_RESULTS_PATH`, including unit, currency when
applicable, precision, rounding, scenario, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue running work
with `analysis_write`. Do not depend on runtime package installation or read private
storage, or call an external provider from Python. If a required observation is
missing, state that it is unavailable and narrow the conclusion.
