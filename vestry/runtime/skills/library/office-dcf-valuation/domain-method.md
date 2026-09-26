# DCF valuation and artifact method

## Scope and required inputs

Establish company or asset, security and share class, valuation date, fiscal
calendar, reporting currency, forecast horizon, discount timing, DCF stage
structure, scenario set, and artifact requirements. Required inputs include
historical operating results, tax, D&A, capex, working capital, debt and other
claims, cash and non-operating assets, diluted shares, and sourced or explicit
assumptions for operations, capital costs, and terminal economics.

## Canonical domain definitions

- UFCF is cash flow available to debt and equity before financing flows.
- WACC uses market-value capital weights; cash is handled in the
  enterprise-to-equity bridge rather than as negative debt.
- Explicit forecast, transition, and terminal periods have distinct economic
  roles. Gordon growth requires `WACC > g`; exit multiple uses a matching
  terminal operating metric.
- Enterprise value reflects operating assets. Equity value adjusts for debt,
  senior claims, minority interests, cash, non-operating assets, and the correct
  diluted share count.
- Hardcoded cells contain source observations or explicit assumptions only;
  model outputs and linkages remain formulas.

## Ordered analysis workflow

1. Normalize and reconcile historical operating, cash-flow, capital-structure,
   share, currency, and fiscal-period inputs.
2. Derive operating drivers and define coherent scenario paths through growth,
   margins, tax, reinvestment, and terminal economics.
3. Project revenue, EBIT, NOPAT, D&A, capex, working capital, and UFCF.
4. Calculate dated cost-of-equity, cost-of-debt, capital weights, and WACC.
5. Discount explicit cash flows under one timing convention; calculate
   supportable Gordon-growth and/or exit-multiple terminal value.
6. Bridge EV to equity and per-share value, then run coherent scenarios and
   two-dimensional sensitivities.
7. Reconcile formulas and evidence, interpret value drivers and limitations,
   and generate the optional workbook from the same validated calculation set.

## Formulas and decision rules

- `UFCF = EBIT * (1 - applicable cash tax rate) + D&A - capex - change in
  operating NWC`.
- `Cost of equity = risk-free rate + beta * equity risk premium + evidenced
  additional premium`.
- `WACC = E/(D+E) * Re + D/(D+E) * Rd * (1-T)` under the stated tax-shield and
  capital definitions.
- `TV_Gordon = UFCF_(n+1)/(WACC-g)`; `TV_multiple = terminal metric * cited exit
  multiple`.
- `EV = sum(discounted explicit UFCF) + discounted TV`.
- `Equity value = EV - debt and senior claims - minority interest + cash +
  evidenced non-operating assets`; divide by matching diluted shares.
- A sensitivity grid uses full valuation formulas and its base intersection
  equals the primary model output.

## Validation and reconciliation

Tie historical drivers to sources; verify projection formulas, scenario
selection, tax treatment, units, currency, discount periods, terminal-period
cash flow, `WACC > g`, exit-multiple basis, EV bridge, and diluted shares.
Recalculate every sensitivity cell and ensure the base cell agrees with the
model. Show terminal-value concentration as an interpretation, not a static
threshold. A workbook must contain source inputs, explicit assumptions, formulas,
checks, and sensitivities and must reproduce the independently calculated
valuation without broken references.

## Scenario interpretation and limitations

Use multi-stage forecasts when economics need a transition to maturity. Stress
operating drivers, reinvestment, discount rate, terminal growth or multiple,
capital claims, and dilution coherently. DCF may be unsuitable or highly
uncertain for early negative cash flows, financial institutions, cyclicals,
restructurings, or separable segments. Never use static industry rates,
multiples, tax rules, or terminal assumptions as defaults; missing evidence
produces an explicit assumption-driven range or omitted method.

## Evidence-bearing output requirements

Return valuation scope, historical drivers, assumptions, forecast UFCF, WACC,
terminal value, EV-to-equity bridge, per-share result, scenarios, sensitivities,
checks, risks, and evidence appendix. Each input identifies source and date;
each output retains formula, period, unit, currency, precision, and assumption
status. A requested workbook is a reproducible artifact of the same analysis,
not a second calculation engine.
