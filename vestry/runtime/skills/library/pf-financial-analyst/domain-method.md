# Financial analysis domain method

## Scope and required inputs

Identify whether the subject is a household, operating business, public company,
or investment. Establish entity, consolidated/standalone scope, accounting basis,
fiscal periods, reporting currency, as-of date, and comparison baseline. Do not
combine scopes until an explicit bridge makes them comparable.

For public-company work, prefer filed statements and reconcile management-adjusted
measures to the closest reported measure. For Vestry-held household or business
facts, use canonical reads before transaction-level reconstruction.

## Canonical domain definitions

- Household ledger, business records, public-company filings, budgets, market
  observations, forecasts, and analyst assumptions remain separate scopes.
- Reported and adjusted measures require an explicit reconciliation. Flow metrics
  use matched periods; balance-sheet ratios use period-end or average balances as
  their stated definition requires.
- Profitability, liquidity, efficiency, leverage, cash quality, valuation, and
  investment return are distinct analytical dimensions.
- A forecast is a driver-based scenario, not a reported fact; a model output is
  not evidence of causation.

## Ordered analysis workflow

- Build horizontal changes and common-size statements before interpreting ratios.
- Profitability: gross, operating, and net margin; ROA and ROE using average balance
  sheet denominators where available; ROIC with an explicit invested-capital basis.
- Liquidity: current ratio, quick ratio, working capital, and cash conversion cycle.
- Efficiency: receivable, inventory, payable, and total-asset turnover with period-
  matched average balances.
- Leverage and coverage: debt/equity, net debt, debt/EBITDA, interest coverage, and
  fixed-charge coverage, each with a stated debt and earnings definition.
- Cash quality: CFO/net income, free cash flow, accruals, capitalized versus expensed
costs, and the reconciliation from earnings to operating cash.

Normalize periods, currency, units, accounting scope, one-time items, and denominator
definitions before calculating. Diagnose statement relationships and cash quality,
then build budget bridges, forecasts, investment returns, or valuation only when
they answer the requested decision.

## Formulas and decision rules

```text
margin = relevant_profit / revenue
ROA = net_income / average_total_assets
ROE = net_income / average_common_equity
current_ratio = current_assets / current_liabilities
net_debt = interest_bearing_debt - eligible_cash
interest_coverage = selected_earnings_measure / interest_expense
free_cash_flow = operating_cash_flow - capital_expenditure
variance = actual - plan
NPV = sum(cash_flow_t / (1 + discount_rate)^t)
```

State every numerator, denominator, sign, and period basis. IRR is the discount
rate that sets NPV to zero and may be ambiguous for non-conventional cash flows.
For budgets, `variance = actual - plan`; decompose revenue into price, volume, and
mix where the data permits, and costs into rate, usage, timing, and scope. The
component bridge must reconcile to the total variance.

## Validation and reconciliation

- Recompute every displayed ratio from the displayed inputs; never average ratios
  from incomparable periods or accounting bases.
- Confirm the balance sheet balances, cash-flow roll-forward closes, and valuation
  bridge uses the same share count, debt, cash, currency, and date.
- Budget decomposition, forecast statements, investment cash flows, and valuation
  bridges must reproduce their displayed totals and endpoints.

## Scenario interpretation and limitations

Project operating drivers first, then statements and cash. Opening balances must
roll to closing balances, retained earnings must reflect profit/distributions, and
cash must reconcile across all statements. Separate base, downside, and upside
assumptions. For investments, calculate NPV and IRR from dated cash flows and state
discount-rate and terminal-value assumptions. For company valuation, use DCF,
comparable multiples, or SOTP only when their inputs and scope are supportable;
reconcile enterprise value to equity value and diluted per-share value.

Change coherent driver sets rather than isolated output cells. Negative or volatile
cash flow, accounting changes, partial periods, thin market evidence, or non-
conventional cash flows can make a standard ratio, DCF, or IRR unsuitable. Treat
correlation and modeled sensitivity as conditional evidence, not causal proof.

## Evidence-bearing output requirements

Provide entity/scope/date/currency/basis, normalized source tables, calculations,
bridges, assumptions, scenarios, checks, and evidence gaps. Finish with the decision
implication, the two or three governing drivers, and a sensitivity that can change
the conclusion. Every observation names its source/date and every derived result
identifies its formula and input set.
