# Long-horizon DCF domain method

## Scope and required inputs

- Define issuer, security, valuation date, currency, FCFF or FCFE convention,
  explicit forecast and terminal horizons, discount timing, and diluted shares.
- Require comparable historical revenue or segment drivers, EBIT/taxes, D&A,
  capex, working capital, operating cash flow, debt, cash, non-operating items,
  leases and other claims, plus dated market inputs for cost of capital.
- Forecast growth, margins, reinvestment, dilution, risk-free rate, risk premium,
  beta, debt cost, and terminal economics are separately sourced or labeled
  user/model assumptions.
- Missing debt, cash, claims, share count, currency, or core cash-flow history
  prevents a complete per-share value.

## Canonical domain definitions

- FCFF = NOPAT + operating noncash charges - capex - change in operating working
  capital, with a consistent treatment of other operating investments.
- FCFE = net income + noncash charges - capex - change in working capital + net
  borrowing and is discounted at cost of equity.
- Enterprise value is the value of operations to all capital providers. Equity
  value follows only after a complete non-operating asset and senior-claim
  bridge.
- Terminal value is continuing value beyond the explicit forecast. Sustainable
  terminal growth requires a compatible reinvestment rate and return on capital.
- Historical FCF, normalized FCF, and owner earnings are distinct and must not
  be substituted without a bridge.

## Ordered analysis workflow

1. Reconcile historical statements and normalize one-time items, acquisitions,
   cyclicality, taxes, stock compensation, leases, and working-capital timing.
2. Select FCFF or FCFE and build the historical cash-flow bridge.
3. Forecast operating drivers first, then taxes, reinvestment, capex, working
   capital, cash flow, and dilution. Use segments where their economics differ.
4. Fade growth and margins toward an evidence-supported mature state; tie
   growth to reinvestment and incremental returns.
5. Construct WACC or cost of equity from dated inputs and apply consistent
   mid-year/end-year and stub-period discounting.
6. Calculate present values, terminal value, enterprise-to-equity bridge,
   diluted per-share range, and price comparison.
7. Run operating, WACC/g, and terminal-method sensitivities; state model failure
   conditions and evidence that would update assumptions.

## Formulas and decision rules

- Ke = Rf + beta × ERP under CAPM, plus only separately justified adjustments.
- After-tax Kd = pre-tax Kd × (1 - applicable marginal tax rate).
- WACC = Ke × E/V + Kd_after × D/V, using market-value weights and separately
  including other capital classes when material.
- PV(CF_t) = CF_t / (1 + discount rate)^t under the declared timing convention.
- Gordon terminal value = CF_(n+1) / (discount rate - g), requiring discount
  rate > g.
- Sustainable growth = reinvestment rate × return on incremental capital.
- Enterprise value = sum of explicit FCFF present values + terminal present
  value. Equity value adds non-operating assets and deducts debt and senior
  claims. Per-share value uses diluted shares.
- Margin of safety = (intrinsic value - dated price) / intrinsic value.
- Scenario expected value = sum of explicit scenario probability × value;
  probabilities sum to one.
- DCF is rejected or heavily qualified when cash flows, capital structure, or
  terminal economics cannot be bounded. Use a method suited to the business.

## Validation and reconciliation

- Tie historical revenue, EBIT, taxes, cash flow, debt, cash, and shares to
  source periods; explain every normalization.
- Reconcile modeled cash flow both from operating drivers and the cash-flow
  statement where possible. Do not hide residuals.
- Check currency, units, signs, nominal/real consistency, average balances,
  discount timing, and share dilution.
- Ensure WACC weights sum correctly; terminal denominator is positive; terminal
  margins, growth, reinvestment, and returns are mutually consistent.
- Reconcile present values to enterprise value and every enterprise-to-equity
  adjustment to per-share value exactly.
- Independently verify sensitivity cells and disclose terminal value as a share
  of enterprise value.

## Scenario interpretation and limitations

- Each scenario changes named operating, reinvestment, dilution, financing, and
  terminal assumptions coherently. Avoid arbitrary percentage shifts to the
  final answer.
- Sensitivity ranges are centered on evidence-supported assumptions rather than
  fixed rates. Include a material operating driver as well as WACC/g.
- DCF is fragile for negative or volatile cash flows, changing capital
  structure, financial institutions, early-stage optionality, cyclically peak
  margins, or acquisition dependence.
- Terminal value often dominates long-duration results. A precise spreadsheet
  does not reduce business uncertainty.
- Current price and consensus are external comparisons, not targets used to
  reverse-engineer assumptions.

## Evidence-bearing output requirements

- State valuation date, currency, FCFF/FCFE choice, timing convention, forecast
  horizon, and diluted-share basis.
- Show normalized history, operating assumptions by scenario, WACC/cost-of-
  equity build, forecasts, present values, terminal calculation, enterprise-to-
  equity bridge, and per-share ranges.
- Include terminal-value share, WACC/g and operating sensitivities, margin of
  safety, failure conditions, and unavailable inputs.
- Tag every input as reported fact, sourced benchmark, user assumption, or model
  assumption and map every derived value to its formula and evidence.
- Present a conditional range and what would move it; tables, charts, and
  artifacts must reconcile to the same model.
