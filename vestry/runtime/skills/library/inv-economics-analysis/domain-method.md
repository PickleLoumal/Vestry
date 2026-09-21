# Economics analysis domain method

## Scope and required inputs

- Define geography, as-of date and data vintage, forecast horizon, comparison
  period, asset or sector question, base currency, and whether the task is
  descriptive, causal, scenario-based, or comparative.
- Require dated primary observations for growth, inflation, labor, consumption,
  production and surveys, policy rates and balance sheets, fiscal stance,
  sovereign curves, real yields or inflation compensation, and credit
  conditions relevant to the question.
- Record release date, reference period, frequency, seasonal adjustment,
  annualization, preliminary/final status, revision history, and source
  methodology for every series.
- Market prices, FX, commodities, confidence, volatility, or external forecasts
  are optional and must be timestamp-aligned. Missing series narrow the
  conclusion rather than becoming neutral inputs.

## Canonical domain definitions

- A level, growth rate, change, index diffusion reading, and contribution are
  distinct quantities. Do not compare them as if they share units.
- Nominal quantities include price effects; real quantities use a stated
  deflator. Seasonally adjusted and unadjusted observations are not mixed.
- Cycle phase is a synthesis of growth level, direction, breadth, and policy or
  financial conditions; it is not determined by one indicator.
- Policy stance compares the policy setting with inflation, activity, and an
  explicitly defined neutral or expected path. A rate move alone is not the
  stance.
- A yield-curve spread is long maturity minus short maturity on synchronized,
  definition-compatible yields. Steepening must state whether it is driven by
  the long end, short end, or both.
- Credit spread is compensation over a matched risk-free curve under the cited
  convention. Spread levels from different duration or rating mixes are not
  directly comparable.

## Ordered analysis workflow

1. Freeze the as-of vintage and build a release calendar so no later revision
   leaks into a historical interpretation.
2. Normalize frequency, seasonal basis, annualization, currency, maturity, and
   source definitions; preserve both first-release and latest-vintage values
   when revision behavior matters.
3. Analyze growth composition and breadth, inflation composition and momentum,
   labor demand/supply, household demand, business activity, and leading versus
   coincident indicators.
4. Assess monetary and fiscal stance, yield-curve shape and drivers, real yields,
   bank lending, liquidity, and credit spreads.
5. Compare regions only after aligning definitions; map policy divergence,
   currency channels, trade, commodities, and external-financing exposure.
6. Build coherent growth-inflation-policy scenarios and translate transmission
   channels to assets or sectors without treating correlations as laws.
7. Identify confirming indicators, contradictions, revision risk, and the next
   releases that could change the regime assessment.

## Formulas and decision rules

- Period growth = current / prior - 1. CAGR = (ending / beginning)^(1/n) - 1.
- Annualized growth from m periods per year = (current / prior)^m - 1; do not
  describe a simple multiplied rate as exact annualization.
- Approximate real growth = nominal growth - inflation; use the exact Fisher
  relation when precision matters: (1 + nominal)/(1 + inflation) - 1.
- Yield-curve spread = synchronized long yield - short yield.
- Approximate real yield = nominal yield - matched inflation expectation.
  Market breakeven is not a pure forecast because it contains risk and liquidity
  premia.
- Credit-spread change is current spread minus prior spread in basis points.
- Sahm-style labor deterioration = current three-month unemployment average
  minus the minimum three-month average over the prior comparison window;
  interpret against the currently published official rule and vintage.
- Standardized surprise = (actual first release - pre-release expectation) /
  historical surprise dispersion, only when a contemporaneous expectation set
  exists.
- Any composite recession or conditions score must disclose components,
  transformations, weights, missing-data policy, calibration sample, and
  validation. Do not present an invented score as an official probability.

## Validation and reconciliation

- Validate series identifiers, units, frequencies, reference periods, timezones,
  release timestamps, seasonal adjustment, and annualization before arithmetic.
- Check nominal component contributions reconcile to the published aggregate
  within source rounding and identify chain-weighting limitations.
- Preserve revisions and benchmark changes; never backtest a real-time call on
  latest-revised data without labeling the look-ahead bias.
- Match yield maturities, credit duration, rating mix, and currency. Avoid
  interpolating missing curve points without a stated method.
- Align cross-country data on comparable definitions and publication lags.
  Purchasing-power and market FX translations answer different questions.
- Recalculate all spreads, momentum measures, scenario tables, and chart values
  from the same frozen vintage.

## Scenario interpretation and limitations

- Define scenarios by growth, inflation, policy, fiscal, credit, and external
  drivers, not generic risk-on/risk-off labels. Explain the transmission path
  and conditions required for each implication.
- Historical lead-lag relationships vary by regime and policy response. Yield
  inversion, survey contraction, credit widening, or a labor trigger is
  evidence, not a deterministic recession clock.
- Market prices embed expectations and premia; they are not unbiased forecasts.
  Survey thresholds and composite indices depend on methodology and coverage.
- Shocks, revisions, structural breaks, and nonlinear policy responses can
  invalidate historical sensitivities. Confidence must fall when signals
  conflict or release coverage is incomplete.

## Evidence-bearing output requirements

- State geography, as-of date, vintage, horizon, frequency conventions, and
  comparison basis before the assessment.
- Present a compact dashboard of growth, inflation, labor, policy, curves, real
  yields, credit, and leading indicators with value, unit, reference period,
  release date, revision status, and direction.
- Separate published observations, market-implied measures, sourced forecasts,
  user assumptions, derived quantities, and interpretation.
- Show each scenario's assumptions, transmission chain, asset or sector
  sensitivities, contradictions, and invalidation conditions.
- End with risks, next releases, unavailable series, and an evidence appendix.
  Avoid unsupported probabilities, fixed dated thresholds, or unconditional
  allocation instructions.
