# Stock valuation domain method

## Scope and required inputs

- Fix issuer, share class, valuation date, reporting and market currency,
  diluted share basis, business stage, sector economics, and requested horizon.
- Require reconciled historical and forward operating metrics, balance-sheet
  claims, cash, non-operating assets, minority interest, leases, preferred or
  hybrid capital, diluted shares, and a dated price.
- Comparable valuation requires an explicit peer rule and synchronized market,
  enterprise-value, and forecast dates. DCF, residual-income, dividend, and NAV
  methods each require their own complete input set.
- Keep facts, external forecasts, user assumptions, and model assumptions
  separate. A method is omitted when its economic denominator is unavailable or
  inappropriate.

## Canonical domain definitions

- Enterprise value values operating assets available to all capital providers.
  Equity value is the residual after adding non-operating assets and deducting
  debt and other senior claims.
- DCF values forecast cash flows; trading comparables apply market-observed
  pricing to matched fundamentals; precedent transactions include control and
  timing effects; residual income values book equity plus future excess returns;
  DDM values distributions; NAV values assets and liabilities.
- A football field displays method ranges. A composite value is optional and
  only meaningful when method weights reflect fit and independence.
- Margin of safety compares a conditional intrinsic-value range with a dated
  price. It is not a guarantee of loss protection.
- Forward, trailing, GAAP, adjusted, per-share, and enterprise denominators are
  distinct and must be named.

## Ordered analysis workflow

1. Diagnose business economics and select methods: DCF for forecastable cash
   flows; sector-appropriate multiples for comparable businesses; residual
   income for meaningful book equity; DDM for stable distributable cash; NAV
   for asset-value structures.
2. Normalize historical statements, forecasts, currency, periods, share count,
   stock compensation, acquisitions, leases, and nonrecurring items.
3. Build each method independently with method-specific assumptions and
   enterprise-to-equity or book-value bridges.
4. Select peers by business model, growth, margins, risk, capital intensity,
   geography, size, and accounting comparability; show exclusions.
5. Produce low/base/high ranges and sensitivities inside each method before
   comparing methods.
6. Reconcile divergence by identifying which cash-flow, return, growth, capital
   structure, or market-pricing assumption causes it.
7. Compare with current price and, where cited, consensus as external context;
   state the evidence that would change the range.

## Formulas and decision rules

- Enterprise value = market capitalization + debt and senior claims + minority
  interest - eligible cash and non-operating investments, under a stated policy.
- Equity value per share = reconciled common equity value / diluted shares.
- DCF present value and terminal formulas follow the selected FCFF or FCFE
  convention; perpetual growth requires discount rate > g.
- Implied enterprise value from a multiple = selected compatible multiple ×
  target denominator. Complete the enterprise-to-equity bridge before dividing
  by shares.
- P/E implied price = selected P/E × compatible diluted EPS. P/B implied price =
  selected P/B × compatible book value per common share.
- Residual income value = current common book value + present value of future
  residual income, where residual income_t = (ROE_t - cost of equity) ×
  beginning common book value_t.
- Gordon DDM value = next-period sustainable dividend / (cost of equity - g),
  requiring cost of equity > g and stable payout economics.
- NAV = fair value of included assets - fair value of liabilities and other
  claims; haircuts and premiums are explicit assumptions.
- Margin of safety = (intrinsic value - price) / intrinsic value. Scenario
  expected value = sum of explicit probability × value.
- Do not average methods mechanically. Weighting requires disclosed fit,
  reliability, overlap, and missing-data rules; highly correlated multiple
  methods do not constitute independent confirmation.

## Validation and reconciliation

- Tie every denominator to source period and definition, and every market value
  to the same valuation date and currency.
- Reconcile enterprise value to equity value for every enterprise method; check
  debt, cash, leases, pensions, preferred equity, minority interest, investments,
  and diluted shares exactly once.
- Validate peer statistics from the displayed observed set and flag negative,
  near-zero, or definition-incompatible denominators instead of forcing a
  multiple.
- Reconcile residual-income book roll-forward, DDM distributions, and NAV asset
  totals to the underlying statements.
- Verify sensitivity tables and range endpoints independently. Current price
  must not be used to tune assumptions.
- Ensure method labels, units, currency, per-share basis, and probability
  weights agree across tables and charts.

## Scenario interpretation and limitations

- Method-specific scenarios vary the economic inputs that drive that method.
  A low/high peer multiple is not the same scenario as a DCF bear/bull case.
- Relative valuation inherits market mispricing and peer-selection bias. DCF is
  duration- and terminal-sensitive. Residual income depends on book quality.
  DDM excludes undistributed value. NAV depends on realizability and control.
- Negative earnings, unstable cash flow, financial-company balance sheets,
  cyclicality, and early-stage optionality may make common methods unreliable.
- Consensus is timestamped opinion, not an anchor. Historical multiple ranges
  may span different business mixes, accounting, rates, and risk regimes.
- Wide method disagreement is information about uncertainty; do not hide it
  behind a precise composite.

## Evidence-bearing output requirements

- State valuation date, currency, diluted-share basis, selected and rejected
  methods, and the economic reason for each choice.
- For every method, show source inputs, normalizations, formulas, bridge,
  assumptions, low/base/high values, and sensitivity or uncertainty.
- Provide a football-field comparison and explicitly explain method divergence,
  overlap, and any weighting used.
- Compare ranges with dated market price and show margin of safety or
  upside/downside without converting it into a guaranteed target.
- Separate reported facts, sourced forecasts, user assumptions, and model
  judgments. Close with failure conditions, missing evidence, and an appendix
  that lets every displayed value be reproduced.
