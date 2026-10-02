# Financial planning domain method

## Scope and required inputs

Define whether the plan covers a household, a business, or linked but separately
reported scopes. Fix the planning date, base currency, horizon, cash-flow cadence,
goals, constraints, tax timing, reserve policy, and minimum cash floor. Separate
actuals, commitments, planned amounts, and assumptions.

## Canonical domain definitions

- Household and business are separate scopes; transfers between them appear once
  in each standalone view with opposite signs and eliminate in the combined view.
- Actual, committed, planned, forecast, and scenario cash flows remain distinct.
- Emergency reserve, operating float, tax reserve, goal balances, and available
  funding cannot reuse the same asset.
- Nominal cash flows use nominal rates; real cash flows use real rates. A target
  gap is the unfunded amount after existing dedicated assets, not gross target size.

## Ordered analysis workflow

1. Reconcile opening liquid assets, liabilities, recurring income, recurring
   expenses, debt service, taxes, and known one-time flows.
2. Construct a period cash schedule: `ending cash = opening cash + inflows -
   outflows + financing/transfers`. A business-to-household transfer appears in
   both scopes with opposite signs and only once in the combined view.
3. Normalize irregular annual or quarterly obligations into the periods when they
   are actually payable; do not smooth them out of the cash-floor calculation.
4. Compare plan with actual using amount and percentage variances, preserving
   uncategorized or unplanned items.

Select the measures the question requires. Household measures may include
savings, reserve coverage, debt service and goal funding; business measures may
include contribution margin, break-even revenue, working capital and operating
runway. Essential/discretionary, fixed/variable and one-time/recurring splits
require supporting records or user confirmation. Category names and unusually
large monthly totals alone do not establish them. Without that detail, use the
recorded aggregate baseline and label exclusions as hypothetical scenarios.

## Formulas and decision rules

```text
ending_cash = opening_cash + inflows - outflows + financing_and_transfers
net_cash_flow = inflows - outflows
budget_variance = actual - plan
reserve_coverage_months = eligible_reserve / essential_monthly_outflow
target_gap = target_amount - dedicated_assets_at_target_date
contribution_margin = (revenue - variable_cost) / revenue
break_even_units = fixed_cost / contribution_per_unit
```

Use amount variance when the plan denominator is zero. Report the first period
below the minimum cash floor rather than dividing by a changing average burn.

## Validation and reconciliation

- Opening plus net flows must equal closing cash for every period; business and
  household transfers must eliminate in the combined view.
- Reserve, goal, and operating balances must not double count the same asset.
- Match nominal cash flows with nominal growth/discount rates and real cash flows
  with real rates. Convert currencies only with dated evidence.
- Goal contributions plus other uses must fit the available cash flow and every
  business/household transfer must eliminate in the combined view.

## Scenario interpretation and limitations

For every target, state the amount, deadline, existing dedicated balance, required
periodic contribution, funding source, and priority relative to other targets.
Compute the gap from the current baseline, not from gross income. Model base,
downside, and upside cases by changing explicit drivers such as income, collection
timing, inflation, interest rate, large expenses, hiring, owner draw, or goal date.
If two goals compete for the same cash, show the allocation trade-off rather than
funding both independently.

A scenario changes explicit drivers and preserves every cash/transfer relationship.
Historical averages do not guarantee future income, inflation, collections, or
returns. Tax effects require current jurisdiction-specific evidence; missing timing
or rule inputs remain assumptions or unavailable.

## Evidence-bearing output requirements

Report scope/date/currency, baseline, cash schedule, reserve and target definitions,
first cash-floor breach or target gap, scenario assumptions, key drivers, chosen
actions, owner, timing, and review measures. Every observed amount identifies its
source and period; every derived amount identifies formula, inputs, and scenario.
