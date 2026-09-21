# Portfolio review domain method

## Scope and required inputs

- Define owner-authorized accounts, included assets and liabilities, valuation
  date, base currency, tax status, objective, horizon, liquidity needs, risk
  tolerance, benchmark, and any policy or target allocation.
- Require positions with quantities and identifiers, cash balances, external
  cash flows, distributions, fees, corporate actions, and synchronized price/FX
  histories over the requested performance window.
- Lot-level gain/loss or tax analysis requires complete lots, acquisition dates,
  cost basis, account type, and current applicable rules. Do not reconstruct
  missing lots from average price.
- Security classifications, fund look-through, factor exposures, constraints,
  expected-return views, and rebalancing costs are optional inputs that must be
  sourced or identified as assumptions.

## Canonical domain definitions

- Portfolio value is the sum of position quantity × dated price translated to
  base currency plus cash and other included assets, minus included liabilities.
- Weight is current market value divided by total included portfolio value.
  Gross and net exposure are separate for leveraged or short portfolios.
- Time-weighted return isolates manager performance from external cash-flow
  timing. Money-weighted return is the internal rate of return experienced by
  the investor. They answer different questions.
- Contribution to return combines beginning weight and asset return under a
  declared attribution convention; unrealized gain/loss is not return
  contribution.
- Volatility, beta, tracking error, drawdown, and correlations are sample
  estimates over a stated frequency and window.
- Diversification depends on common risk drivers and co-movement, not the count
  of tickers.

## Ordered analysis workflow

1. Reconcile account scope, identifiers, quantities, cash, liabilities,
   corporate actions, prices, FX, and external cash flows to the valuation date.
2. Classify exposures by asset class, geography, currency, sector, issuer,
   duration, credit, factor, and liquidity where supported; disclose incomplete
   look-through.
3. Calculate current weights, concentration, policy drift, cost basis context,
   and income exposure.
4. Calculate time-weighted and/or money-weighted performance, contribution,
   benchmark-relative results, volatility, drawdowns, and risk-adjusted metrics
   using aligned observations.
5. Analyze correlations, marginal and component risk, overlap, factor or
   macro concentration, liquidity, leverage, and scenario exposures.
6. Test target allocations or rebalancing alternatives against explicit
   constraints, expected returns, covariance assumptions, taxes, costs, and
   cash needs.
7. Prioritize observations and conditional changes by objective impact; keep
   analysis distinct from any trade proposal or execution.

## Formulas and decision rules

- Weight w_i = market value_i / total portfolio value.
- Subperiod return = (ending value - beginning value - net external flow) /
  beginning value under a timing-consistent convention. TWR chains subperiod
  returns around external flows.
- Money-weighted return solves net present value of dated portfolio cash flows
  and terminal value equal to zero.
- Annualized return = product(1 + periodic returns)^(periods per year / count)
  - 1. Annualized volatility = sample standard deviation × square root of
  periods per year.
- Sharpe = annualized excess return / annualized total volatility. Sortino uses
  a declared downside-deviation target. Calmar = annualized return / absolute
  maximum drawdown.
- Maximum drawdown is the minimum of value / prior running peak - 1; report
  start, trough, recovery, and unresolved status.
- Beta = covariance(portfolio, benchmark) / variance(benchmark). Tracking error
  is annualized standard deviation of active returns; information ratio is
  annualized active return / tracking error.
- Portfolio variance = w'Σw. Component risk contribution_i =
  w_i(Σw)_i / portfolio volatility; contributions reconcile to total volatility.
- Drift = current weight - policy weight. An action threshold is a user policy
  or modeled trade-off, never an unexplained universal percentage.

## Validation and reconciliation

- Tie position market values, cash, liabilities, and total portfolio value to
  the same as-of timestamp and base currency. Resolve duplicate listings,
  stale prices, and nontrading assets explicitly.
- Reconcile all external cash flows, transfers, dividends, fees, taxes, splits,
  mergers, and spin-offs before calculating returns.
- Ensure portfolio and benchmark share dates, frequency, currency, return basis,
  holiday treatment, and dividend convention.
- Check weights and allocation subtotals reconcile to documented coverage; fund
  look-through must not double count both fund and constituents.
- Reconcile asset contributions to total return and component risk to total
  risk within numeric tolerance. Validate drawdown dates against the value path.
- Keep tax lots and account types separate. Missing cost basis, dates, or
  jurisdiction blocks tax conclusions rather than becoming zero tax.

## Scenario interpretation and limitations

- Historical covariance and expected returns are estimation inputs, not facts.
  Show sensitivity to window, frequency, FX basis, benchmark, and constraints.
- MPT, Black-Litterman, risk parity, and policy allocations optimize different
  objectives; compare them on a common risk, return, liquidity, and constraint
  basis rather than selecting one by default.
- Scenario shocks should map through holdings, factors, duration, credit,
  currency, and liquidity. They are conditional losses, not probabilities unless
  a calibrated model is supplied.
- Illiquid assets, embedded derivatives, taxes, turnover, spreads, and
  correlations during stress can make backtested allocations unattainable.
- A review can identify conditional rebalancing candidates but must not assume
  orders, fills, prices, or tax outcomes.

## Evidence-bearing output requirements

- State scope, valuation date, base currency, benchmark, cash-flow treatment,
  history window, frequency, and coverage limitations.
- Provide portfolio snapshot, allocation and concentration, performance
  scorecard, drawdown history, risk and correlation analysis, contribution,
  overlap, liquidity, and policy drift.
- For each modeled allocation, show objective, constraints, expected-return and
  covariance inputs, turnover, costs/taxes assumptions, and before/after risk
  contributions.
- Separate verified holdings and transactions, market observations, user policy,
  model assumptions, and derived results. All totals and charts must reconcile.
- End with prioritized findings, conditional actions, trade-offs, invalidation
  conditions, unavailable data, and an evidence appendix; execution remains a
  separate explicit write/proposal workflow.
