# Discounted-cash-flow modeling method

## Scope and required inputs

Define the company or asset, security and share class, valuation date, fiscal
calendar, reporting currency and scale, forecast horizon, DCF type, discount
timing convention, scenario set, and requested output. Required company inputs
include reconciled revenue and operating profit, cash taxes, D&A, capex, working
capital, debt and debt-like claims, cash and non-operating assets, diluted
shares, and any segment economics. Every growth, margin, reinvestment, capital-
structure, risk-free, beta, risk-premium, credit-spread, tax, terminal-growth,
and exit-multiple assumption needs a source or explicit user-assumption status.

Read `TROUBLESHOOTING.md` whenever a required input, reconciliation, formula,
or sensitivity check fails.

## Canonical domain definitions

- Unlevered free cash flow (UFCF) belongs to all capital providers and excludes
  interest and debt principal.
- WACC uses market-value equity and debt weights. Cash affects the
  enterprise-to-equity bridge; it does not create a negative debt weight.
- The explicit forecast models a finite transition from current economics to a
  supportable steady state. Terminal value represents cash flows beyond it.
- A Gordon-growth terminal value uses the first post-forecast cash flow and
  requires `WACC > perpetual growth`. An exit-multiple terminal value uses a
  matching terminal operating metric and cited multiple basis.
- Enterprise value is the present value of operating cash flows. Equity value
  is enterprise value less debt and other senior claims plus cash and evidenced
  non-operating assets, adjusted for minority or cross-holding interests.
- Reported observations, outside benchmarks, user assumptions, formulas, and
  outputs remain distinct.

## Ordered analysis workflow

1. Normalize sufficient historical statements and operating drivers across
   fiscal periods, currency, units, acquisitions, disposals, and accounting
   definitions.
2. Diagnose revenue growth, margins, taxes, D&A, capex, working capital, cash
   conversion, returns on invested capital, and cyclicality.
3. Build coherent bear, base, and bull driver paths, including a transition to
   terminal economics; use one selected-assumption layer for the model.
4. Project revenue, EBIT, taxes, NOPAT, D&A, capex, working capital, and UFCF.
   Segment forecasts precede consolidation when segment economics differ.
5. Calculate cost of equity, cost of debt, capital weights, and WACC from dated
   inputs on a consistent nominal/real and currency basis.
6. Apply the stated beginning-, mid-, or end-period discount convention to
   explicit cash flows and terminal value without mixing timing bases.
7. Calculate one or both supportable terminal methods and bridge enterprise
   value to diluted per-share equity value.
8. Run two-dimensional sensitivities and coherent operating scenarios whose
   center/base cell exactly reproduces the model's base output.
9. Reconcile all formulas and source observations, then interpret value drivers,
   terminal concentration, downside, and evidence gaps.

## Formulas and decision rules

- `NOPAT = EBIT * (1 - applicable cash tax rate)`, adjusted for explicitly
  modeled loss and tax-attribute treatment.
- `UFCF = NOPAT + D&A - capex - change in operating NWC`.
- `Cost of equity = risk-free rate + beta * equity risk premium + any separately
  evidenced premium`.
- `After-tax cost of debt = pre-tax cost of debt * (1 - applicable marginal tax
  rate)` when the tax shield is usable.
- `WACC = E/(D+E) * cost of equity + D/(D+E) * after-tax cost of debt`, using
  market values and explicit treatment of preferred or other capital.
- `Discount factor_t = 1 / (1 + WACC)^t` under the stated timing convention.
- `TV_Gordon = UFCF_(n+1) / (WACC - g)`.
- `TV_multiple = terminal operating metric * supportable exit multiple`.
- `EV = sum(PV of explicit UFCF) + PV of terminal value`.
- `Equity value = EV - debt and senior claims - minority interest + cash +
  evidenced non-operating assets`; `per-share value = equity value / matching
  diluted shares`.

## Validation and reconciliation

Recompute historical drivers from source values and ensure projection formulas
reference the selected assumption layer. Confirm signs, currency, nominal/real
basis, fiscal periods, tax method, D&A, capex, NWC, diluted shares, and every
enterprise-to-equity adjustment. Test `WACC > g`, terminal-period UFCF, terminal
discount timing, and the exit metric/multiple basis. Reconcile scenario and
sensitivity base cases to the primary model and ensure an odd-dimension table's
center is the exact base assumptions. Explain terminal value as a share of EV
without applying an unsupported pass/fail threshold. A workbook must have no
broken formula or source reference and must reproduce the independently
calculated checks.

## Scenario interpretation and limitations

Scenarios change operating and valuation drivers coherently; they are not
isolated WACC or growth nudges presented as forecasts. Stress revenue, margins,
reinvestment, tax usage, dilution, capital structure, terminal economics, and
the forecast horizon. Negative or volatile cash flow, early-stage economics,
financial institutions, cyclicality, major restructurings, and sum-of-parts
businesses may require a longer transition, different method, or no supportable
DCF. Do not infer current rates, market premiums, tax rules, or terminal
benchmarks from static examples. Missing material inputs produce an explicit
assumption-driven range or omission, not a silent default.

## Evidence-bearing output requirements

Provide valuation date, method, currency, historical driver table, scenario
assumptions, projected UFCF, WACC components, discount timing, terminal values,
enterprise-to-equity bridge, diluted per-share range, sensitivities, checks,
risks, and evidence appendix. Every external input names its source and date;
every derived output identifies its formula and input set. Show reported facts,
benchmarks, assumptions, and calculations separately. A workbook must contain
source observations, formulas, scenario drivers, checks, and sensitivities, and
the inline answer must remain interpretable without the artifact.
