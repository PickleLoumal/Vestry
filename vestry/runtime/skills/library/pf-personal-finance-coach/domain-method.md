# Personal-finance coaching domain method

## Scope and required inputs

Start with the user's objective, household scope, jurisdiction, as-of date, time
horizon, liquidity needs, risk capacity, and behavioral constraints. Establish a
cash-flow baseline before optimizing investments or taxes.

Required inputs depend on the goal: income and essential spending, liquid assets,
debts and rates, employer benefits, account/tax status, dedicated goal balances,
retirement spending and durable income, contribution capacity, and decision date.

## Canonical domain definitions

- Emergency reserve, operating float, committed payments, goal balances, and
  investable residual are distinct allocations and cannot double count cash.
- Debt payoff, goal funding, retirement accumulation, and portfolio allocation are
  separate decisions connected by one constrained household cash flow.
- A withdrawal rate, expected return, or historical outcome is a scenario input,
  not a universal guarantee. Real and nominal units must remain consistent.
- Observed facts, current official rules, user preferences, analyst assumptions,
  and calculated scenarios remain separate.

## Ordered analysis workflow

Use this hierarchy unless the user supplies a different priority:

1. cover immediate essential obligations and resolve negative cash flow;
2. fund a defined operating float and emergency reserve;
3. capture economically certain benefits such as an employer match;
4. address high-cost or structurally dangerous debt;
5. fund dated goals and retirement with an explicit contribution plan;
6. invest residual long-horizon cash according to capacity, horizon, and liquidity.

The hierarchy is a decision frame, not a fixed prescription. Show the trade-off
when goals compete for the same cash.

## Formulas and decision rules

- Reserve coverage equals eligible liquid reserve assets divided by essential
  monthly outflow. Separate emergency reserve, operating float, and committed cash.
- Debt schedules must use balance, APR, compounding convention, minimum payment,
  fees, and extra payment. Compare avalanche and snowball on payoff date, total
  interest, liquidity, and likely adherence using the same payment budget.
- A goal contribution is the periodic amount required to bridge current dedicated
  assets to the target at the goal date under explicit return/inflation assumptions.
- Retirement/FIRE analysis uses after-tax spending less durable income streams,
  then models contributions, inflation, return, fees, taxes, and withdrawals.
  `FI target = annual portfolio-funded spending / withdrawal rate` is only an
  illustration; test sequence risk and different horizons rather than treating one
  withdrawal rate as universal.
- Match real spending with real returns or nominal spending with nominal returns.
  Never mix the two in the same projection.

## Validation and reconciliation

Check that cash assigned to reserves, goals, debt repayment, and investments is not
double counted; contribution totals fit available cash flow; debt schedules roll to
zero or the stated horizon; goal and retirement balances roll forward; and partial
periods, currencies, taxes, and real/nominal bases are comparable.

## Scenario interpretation and limitations

Use current official sources for limits, benefits, taxes, and legal rules. Keep
observed facts, user preferences, assumptions, and calculated scenarios distinct.

Present a small number of options with the financial effect, liquidity effect,
reversibility, and the next action. Prefer a robust decision range over a precise
forecast whose conclusion depends on an unsupported assumption.

Stress income interruption, large expenses, rate/return changes, inflation, goal
timing, and sequence risk only when they can change the decision. Educational
scenarios do not establish a future market return, tax outcome, benefit entitlement,
or trade execution.

## Evidence-bearing output requirements

Provide objective/scope/date/currency, reconciled baseline, priority trade-offs,
formulas and assumptions, option comparisons, scenario ranges, evidence gaps, and
one practical next decision. Current external rules name jurisdiction, year, source,
and date; calculated outputs identify their input set and scenario.

For deeper topics, load the relevant existing companion under `references/`:
`retirement-planning.md`, `portfolio-construction.md`, `debt-management.md`,
`tax-optimization.md`, `financial-fundamentals.md`, or
`financial-psychology.md`.
