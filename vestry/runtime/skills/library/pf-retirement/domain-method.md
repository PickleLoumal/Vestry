# Retirement planning domain method

## Scope and required inputs

Define household members, jurisdiction, current age/date, target retirement dates,
planning horizon, base currency, account tax treatment, current assets/liabilities,
contributions, retirement spending, durable income streams, legacy goals, and the
minimum liquidity reserve. Preserve the distinction between household facts,
current official rules, and scenario assumptions.

## Canonical domain definitions

- Accumulation, retirement-date readiness, portfolio-funded spending gap,
  withdrawal policy, tax-bucket sequencing, and longevity risk are distinct parts
  of one household cash-flow model.
- Durable income is modeled as dated cash flows with indexing, tax, and survivor
  terms; it is not also counted as a portfolio asset unless explicitly valued once.
- Taxable, tax-deferred, tax-free, reserve, pension, and annuity balances retain
  their own legal/economic treatment before aggregation.
- Real and nominal values are separate bases. A withdrawal rate or FI target is a
  scenario convention, not a guaranteed safe outcome.

## Ordered analysis workflow

1. Estimate retirement spending by category and timing rather than applying one
   replacement-rate assumption. Include taxes, health costs, housing transitions,
   irregular capital needs, and any goal that continues into retirement.
2. Model pensions, government benefits, annuities, wages, and other durable income
   separately by start date, indexing rule, tax treatment, and survivorship terms.
3. The portfolio-funded gap is spending and taxes less durable income. Do not count
   the same income stream as both an asset value and a future cash flow.
4. Roll every account from opening balance through contributions, returns, fees,
   conversions, withdrawals, taxes, and ending balance. Keep taxable, tax-deferred,
   and tax-free accounts separate before aggregating.

Use consistent real or nominal units. Convert a nominal return to a real return as
`(1 + nominal) / (1 + inflation) - 1`; do not merely subtract inflation when the
distinction is material.

## Formulas and decision rules

```text
portfolio_funded_gap_t = spending_t + taxes_t - durable_income_t
FI_target = annual_portfolio_funded_spending / selected_withdrawal_rate
real_return = (1 + nominal_return) / (1 + inflation) - 1
ending_account_t = opening_account_t + contributions_t + returns_t
                   - fees_t - taxes_t - withdrawals_t + conversions_net_t
```

A simple FI target equals annual portfolio-funded spending divided by a chosen
  withdrawal rate, but it is only a transparent reference point.
Project accumulation under explicit contributions, growth, inflation, fees, and
  taxes. Compare the projected retirement-date assets with the assets required by
  the selected withdrawal method.

## Validation and reconciliation

- Contributions and withdrawals must fit the household cash flow and applicable
  account constraints. Verify no reserve or account is counted twice.
- Each account roll-forward and the aggregate portfolio roll-forward must close.
- Match longevity horizon, survivor spending, inflation, currency, and tax basis
  across scenarios; disclose fees and return timing.
- Reconcile durable income, portfolio withdrawals, taxes, reserves, legacy goals,
  and household spending without double counting.

## Scenario interpretation and limitations

Test fixed real withdrawals, guardrails, percentage-of-portfolio spending, and
  liability-matched near-term spending where relevant. State how each rule responds
  to poor returns and inflation.
Model sequence risk with historical or explicitly seeded stochastic paths, not
  just average return. Report depletion probability or path count, worst cash shortfall,
  spending cuts, and terminal distribution for the stated horizon.
Evaluate benefit-claiming, annuitization, conversion, contribution, and
  withdrawal-order scenarios only with current jurisdiction-specific rules and
  explicit tax assumptions.

Historical paths and seeded simulations illustrate conditional outcomes; they do
not prove a probability distribution. Longevity, inflation, tax law, health costs,
benefit rules, returns, fees, and household changes remain explicit limitations.

## Evidence-bearing output requirements

Report scope/date/currency, account and tax-bucket baseline, spending and durable-
income schedule, readiness gap, required contribution or retirement-date adjustment,
withdrawal scenarios, first vulnerable years, major levers, path statistics, and
which official-rule inputs require refresh. Every external rule or assumption states
source/year/status and every derived value identifies formula and scenario. Do not
restore or mutate source records through this planning method.
