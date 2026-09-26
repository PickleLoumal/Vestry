# Dividend analysis domain method

## Scope and required inputs

- Define issuer or portfolio, security type, share class, reporting and payment
  currency, valuation date, income horizon, account tax context when supplied,
  and whether the payout is regular, special, variable, preferred, REIT, MLP, or
  another distribution.
- Require declared and paid dividend history with ex, record, and payment dates;
  adjusted price and split history; diluted shares; earnings; operating cash
  flow; capex; debt; interest; liquidity; and the sector-appropriate payout
  denominator.
- For portfolio income, require user-authorized quantities, tax lots only when
  relevant, FX assumptions, reinvestment policy, and cash-flow dates.
- Forward dividends, growth, stress shocks, tax rates, and peer benchmarks are
  explicit assumptions or sourced observations, never hidden defaults.

## Canonical domain definitions

- Trailing dividend is the sum actually paid per share over a declared trailing
  period. Forward dividend is a stated or explicitly extrapolated future amount.
- Regular and special dividends are separate series. A variable distribution
  must not be annualized as a stable quarterly dividend.
- EPS payout ratio = regular dividends per share / matching diluted EPS.
  Cash payout ratio = total cash dividends / matching free cash flow.
- For REITs or other specialized structures, use the accepted cash earnings
  denominator such as AFFO only when its reconciliation is available.
- Dividend safety describes coverage and resilience; dividend growth describes
  the historical or assumed change in payout; yield describes payout relative
  to a dated price. None alone establishes total-return attractiveness.

## Ordered analysis workflow

1. Classify the security and payout type, then align declaration, ex, payment,
   fiscal, and price periods.
2. Normalize splits, special payments, currency, per-share versus total amounts,
   acquisitions, and reported versus adjusted earnings or cash-flow measures.
3. Calculate trailing and forward yield, compatible payout and coverage ratios,
   dividend growth, cash-flow support, leverage, liquidity, and historical
   reliability.
4. Compare payout growth with per-share earnings and free-cash-flow growth; test
   whether payout-ratio expansion is doing the work.
5. Place yield in the company's own history, a definition-compatible peer set,
   and a dated risk-free or income benchmark.
6. Stress the matching denominator, refinancing burden, working capital, capex,
   FX, and dilution under named scenarios.
7. For a portfolio, aggregate the actual payment schedule by currency and
   translate only under explicit FX assumptions.

## Formulas and decision rules

- Trailing yield = trailing dividends per share / dated adjusted share price.
- Forward yield = forecast next-period dividends per share / dated price.
- Dividend CAGR over n years = (ending annual regular dividend / beginning
  annual regular dividend)^(1/n) - 1.
- Cash coverage = matching free cash flow / total regular cash dividends;
  payout ratio is its reciprocal when both are positive.
- Free cash flow = operating cash flow - capital expenditures under a declared
  maintenance/total-capex convention.
- Yield spread = security yield - matched benchmark yield, with date, duration,
  currency, and tax treatment stated.
- Yield on cost = current annual dividend per share / original cost per share.
  It describes the holder's history, not current opportunity cost.
- Portfolio annual income = sum of quantity × expected cash dividend per share,
  translated at stated FX assumptions. Weighted yield uses current market value
  weights.
- A composite safety score is optional only when dimensions, weights, sector
  adjustments, missing-data policy, and evidence are disclosed. Prefer the
  underlying coverage and trend observations.

## Validation and reconciliation

- Reconcile cash dividends paid to per-share dividends × weighted shares,
  allowing explicitly explained timing and withholding differences.
- Match payout numerator and denominator periods and definitions; never combine
  forward dividends with trailing earnings without labeling it.
- Reconcile splits, spin-offs, return-of-capital classifications, special
  dividends, and foreign-currency translations before calculating growth.
- Check cash coverage against debt maturities, interest, mandatory preferred
  payments, leases, and minimum reinvestment where material.
- Verify portfolio quantities, prices, payment dates, currencies, and aggregate
  income totals; do not fill missing holdings or dividends with zero.
- Compare peers only on like security types and cash-flow definitions.

## Scenario interpretation and limitations

- Stress revenue or operating drivers through the correct payout denominator;
  do not apply an earnings shock to a REIT AFFO analysis without a bridge.
- Include at least a current-policy case and adverse cases tied to historical
  trough cash flow, refinancing, working-capital, capex, or currency conditions
  relevant to the issuer. Stress sizes are named assumptions.
- DRIP projections depend on future price, dividend growth, taxes, fees, and
  reinvestment timing; show these assumptions and avoid deterministic
  compounding claims.
- High yield may reflect falling price, special payouts, financial distress, or
  classification effects. Historical uninterrupted payments do not guarantee a
  future declaration.
- Tax treatment and payout rules are jurisdiction- and time-sensitive; cite
  current official guidance rather than embedding permanent rates.

## Evidence-bearing output requirements

- State security and payout classification, as-of price, currency, periods, and
  whether each dividend figure is paid, declared, or forecast.
- Present dividend history, yield context, payout and coverage, cash-flow and
  balance-sheet support, stress results, peer comparison, and portfolio income
  schedule when requested.
- Show formulas, units, denominator definitions, regular-versus-special
  treatment, and all growth, FX, reinvestment, tax, or stress assumptions.
- Distinguish reported facts, sourced benchmarks, user assumptions, and derived
  results. Identify unavailable data and how it limits the conclusion.
- End with evidence-backed risks and monitoring triggers tied to declarations,
  coverage, leverage, liquidity, and business drivers; do not turn a safety
  analysis into an unsupported trade signal.
