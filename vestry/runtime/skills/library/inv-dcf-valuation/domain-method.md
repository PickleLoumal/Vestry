# DCF valuation domain method

## Scope and required inputs

- Fix issuer, security, valuation date, reporting currency, explicit forecast
  horizon, cash-flow convention (FCFF or FCFE), discount timing, and diluted
  share basis.
- Require comparable historical revenue or segment drivers, EBIT and taxes,
  D&A, capital expenditure, working-capital investment, operating cash flow,
  debt, cash, non-operating assets and liabilities, minority interest, leases,
  and diluted shares.
- Require dated inputs for risk-free rate, equity risk premium, beta or another
  risk model, debt cost, and market-value capital structure when WACC is used.
- Keep reported facts, external benchmarks, user assumptions, and analyst
  assumptions in separate fields. Missing bridge inputs prevent a complete
  per-share value and must not be replaced silently.

## Canonical domain definitions

- FCFF = EBIT × (1 - normalized tax rate) + D&A - capex - change in operating
  working capital, adjusted consistently for other operating noncash items.
- FCFE = net income + noncash charges - capex - change in working capital + net
  borrowing. FCFE is discounted at cost of equity, not WACC.
- Enterprise value is the present value of FCFF. Equity value is enterprise
  value plus non-operating assets minus debt and debt-like claims, minority
  interest, and other senior claims.
- Economic free cash flow treats stock compensation and dilution consistently:
  either deduct the economic cost or model resulting share dilution without
  double counting.
- Terminal value represents the continuing value after the explicit period; it
  is not an additional operating forecast.

## Ordered analysis workflow

1. Reconcile historical statements and normalize acquisitions, disposals,
   one-time items, taxes, stock compensation, leases, and cyclicality.
2. Select FCFF or FCFE based on business and capital-structure stability. State
   why the chosen method fits.
3. Forecast operating drivers before cash flow: segment volume/price or revenue,
   margins, taxes, D&A, capex, working capital, and dilution.
4. Fade growth, margins, and reinvestment toward an economically sustainable
   terminal state consistent with industry structure and return on capital.
5. Build cost of capital from dated components and apply mid-year or end-year
   discounting consistently, including any stub period.
6. Calculate explicit-period present values, terminal value, enterprise-to-
   equity bridge, diluted per-share value, and market-price comparison.
7. Run operating and valuation sensitivities; identify which assumptions drive
   most of the range and which conditions invalidate the model.

## Formulas and decision rules

- Cost of equity under CAPM: Ke = Rf + beta × ERP, plus only separately sourced
  and non-overlapping risk adjustments.
- After-tax debt cost: Kd_after = Kd_pre × (1 - applicable marginal tax rate).
- WACC = Ke × E/(D+E) + Kd_after × D/(D+E), using market-value weights and
  separately treating preferred or hybrid capital when material.
- Present value: PV(CF_t) = CF_t / (1 + discount rate)^t, modified consistently
  for stub or mid-year timing.
- Perpetual-growth terminal value: TV_n = CF_(n+1) / (discount rate - g), where
  discount rate must exceed g.
- Exit-multiple terminal value is permitted only with a definition-compatible,
  mature peer benchmark and must be cross-checked against implied growth and
  return economics.
- Margin of safety = (intrinsic value - market price) / intrinsic value.
  Upside/downside to price = intrinsic value / market price - 1.
- Probability-weighted value = sum of scenario probability × scenario value;
  probabilities must sum to one and remain explicit assumptions.
- Reject or qualify the method when cash flow, leverage, or terminal economics
  cannot be bounded credibly; use a more suitable method for financials,
  pre-revenue firms, or asset-value businesses.

## Validation and reconciliation

- Tie historical modeled revenue, EBIT, taxes, cash flow, debt, cash, and shares
  to source periods and document every normalization.
- Reconcile FCFF independently from both operating drivers and the cash-flow
  statement where possible. Explain residuals rather than forcing equality.
- Check units, currency, signs, average versus ending balances, and nominal
  versus real assumptions.
- Confirm present values sum to enterprise value and the complete
  enterprise-to-equity bridge reaches equity value and per-share value exactly.
- Check WACC component weights sum to one, terminal denominator is positive,
  terminal growth is consistent with reinvestment and ROIC, and terminal margin
  is not an unexplained peak.
- Report terminal value as a share of enterprise value and inspect implausible
  dependence on it. Verify sensitivity cells independently from the base case.

## Scenario interpretation and limitations

- Vary named revenue, margin, reinvestment, tax, dilution, cost-of-capital, and
  terminal assumptions. Each scenario must be internally coherent rather than
  a mechanical percentage shift to final value.
- Use sensitivities around the evidence-supported base assumptions, not fixed
  universal grids. Include at least discount rate versus terminal growth and
  one material operating driver.
- DCF precision degrades with negative or unstable cash flow, changing capital
  structure, cyclically elevated margins, acquisition dependence, or long
  duration. A narrow numerical output does not imply narrow uncertainty.
- Current market price is a comparison point, not an input used to tune
  assumptions. Consensus is a cross-check, not evidence that a forecast is
  correct.

## Evidence-bearing output requirements

- Show source-period base metrics, normalized historical drivers, and an
  assumption ledger identifying fact, benchmark, user, or analyst provenance.
- Present forecast tables, WACC build, discount factors, terminal calculation,
  enterprise-to-equity bridge, diluted per-share range, and current-price
  comparison with units and currency.
- Include scenario definitions and probabilities, sensitivity tables, terminal-
  value share, major failure conditions, and the unavailable inputs that limit
  confidence.
- Every displayed derived value must map to its formula and cited inputs.
  Tables, charts, and downloadable artifacts must reconcile to the same model.
- Phrase the result as a conditional range and explain what evidence would move
  the range; do not publish an uncited point target or hide assumption-only
  illustrations among reported facts.
