# CFO advisory domain method

## Scope and required inputs

Use this method after the entrypoint has established the company, reporting
currency, as-of date, planning horizon, and decision to support. Required inputs
depend on that decision: opening cash and restrictions, actual cash flows,
committed obligations, operating drivers, headcount plan, customer/cohort data,
capital structure, financing terms, management plan, and minimum cash floor.

## Canonical domain definitions

- Actuals, commitments, management plan, external benchmarks, analyst assumptions,
  and calculated scenarios remain separate.
- Gross burn is recurring operating outflow before operating receipts; net burn
  offsets operating receipts. Runway is a cash-floor result, not an income-statement
  loss divided into cash.
- ARR is recurring run-rate revenue under a stated definition; cohort NRR, CAC,
  LTV, payback, contribution margin, and break-even each retain their own population
  and period basis.
- Unrestricted cash, designated reserves, operating float, committed cash, and
  investable excess are mutually exclusive components of one cash bridge.

## Ordered analysis workflow

1. Reconcile opening cash, operating cash flows, financing cash flows, and ending
  cash. Keep unrestricted cash separate from restricted or earmarked balances.
2. Split actuals, committed obligations, management plan, and analyst assumptions.
  Use the same sign convention and period cadence throughout the model.
3. Normalize one-time receipts and expenses before describing recurring economics.
4. Build a monthly cash schedule: `ending cash = opening cash + cash receipts - cash
  payments + financing flows`. The next period must open at the prior ending cash.
5. Reconcile operating metrics and cohorts, then evaluate only the funding,
  treasury, hiring, pricing, or cost decisions relevant to the request.

## Formulas and decision rules

- Gross burn is recurring operating cash outflow before operating receipts. Net
  burn is operating cash outflow less operating cash inflow. State which one is
  used and do not substitute an income-statement loss for cash burn.
- Runway is available unrestricted cash divided by normalized monthly net burn
  only when burn is positive and reasonably stationary. For changing burn, use
  the monthly schedule and report the first period below the required cash floor.
- ARR bridges must reconcile opening ARR plus new, expansion, reactivation, less
  contraction and churn to closing ARR. `NRR = (opening recurring revenue +
  expansion - contraction - churn) / opening recurring revenue` for a fixed cohort.
- Contribution margin equals revenue less variable costs, divided by revenue.
  Break-even units equal fixed cost divided by contribution per unit.
- `LTV = contribution profit per customer period / customer churn rate` is only a
  steady-state illustration. Prefer observed cohort contribution and retention
  curves. Match CAC, LTV, and payback to the same customer definition and cohort.
- CAC payback equals fully loaded acquisition cost divided by periodic gross profit
  from the acquired customer. Separate blended from new-customer CAC.

## Validation and reconciliation

- Cash, ARR, headcount, and cap-table bridges must close exactly to their reported
  endpoints; identify every residual rather than hiding it in an adjustment.
- Recalculate rates from the displayed numerators and denominators and label cohort,
  period, currency, and GAAP/non-GAAP basis.
- Stress the few variables that change the decision, including collection delay
  and fundraising timing, rather than presenting a decorative sensitivity grid.
- Recalculate every rate from displayed numerator and denominator; the monthly
  schedule, ARR bridge, headcount bridge, and cap table must close to their endpoints.

## Scenario interpretation and limitations

Model a base case and the smallest set of decision-relevant alternatives. Change
explicit drivers such as hiring dates, price, volume, collections, churn, gross
margin, capital expenditure, financing date, and financing terms. For fundraising,
show pre-money value, new cash, post-money value, new investor ownership, option-
pool effects, dilution, fees, and the cash-floor date before and after the raise.

For treasury questions, first reserve the emergency or board-designated balance,
near-term committed payments, payroll/tax needs, and normal operating float. Only
the residual is excess cash. Compare destinations by liquidity date, principal
volatility, currency, access constraints, and evidenced yield; never count the
same cash in both the reserve and investable balance.

Runway ratios are unreliable when monthly burn changes materially; use the dated
cash schedule and first cash-floor breach. Benchmark comparisons require matching
stage, geography, business model, and metric definition. Fundraising values do not
predict achievable terms, and treasury yields do not remove liquidity, duration,
credit, or currency constraints.

## Evidence-bearing output requirements

Report the decision, cash-floor date, financing need, operating baseline, metric
definitions, scenario assumptions, major driver sensitivities, and which assumptions
management must validate next. Every external benchmark and financing fact carries
source/date; every derived amount names currency, period, cohort, formula, and inputs.
