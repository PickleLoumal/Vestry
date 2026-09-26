# Estimate analysis domain method

## Scope and required inputs

Fix issuer, metric, fiscal period, currency, GAAP/non-GAAP basis, estimate type,
source population, and observation date. Distinguish management guidance,
sell-side consensus, individual analyst estimates, and analyst-created scenarios.
Never combine them into one unlabeled series.

## Canonical domain definitions

- Estimate level, revision direction, revision breadth, dispersion, and historical
  error are distinct dimensions. None is a substitute for the others.
- A consensus snapshot is defined by metric, fiscal period, basis, contributor
  universe, statistic, currency, source, and observation timestamp.
- Management guidance, sell-side consensus, individual estimates, reported facts,
  and analyst scenarios remain separate evidence classes.

## Ordered analysis workflow

1. Build a period-by-period estimate table with source, observation timestamp,
   sample size when available, low/high/mean or median, and accounting basis.
2. Align fiscal periods and normalize units or currency before comparison.
3. Measure the direction and magnitude of revisions over consistent snapshots.
4. Measure breadth only when upward/downward revision counts refer to the same
   analyst population and window.
5. Compare estimates with management guidance and reported history separately.
6. Test how the estimate path changes valuation or operating conclusions only
   after the expectation data has passed the identity checks.

## Formulas and decision rules

```text
revision_absolute = latest_estimate - prior_estimate
revision_percent = revision_absolute / abs(prior_estimate)
revision_breadth = (upward_revisions - downward_revisions) / covered_analysts
dispersion_range = high_estimate - low_estimate
dispersion_percent = dispersion_range / abs(center_estimate)
forecast_growth = forecast_period / comparable_period - 1
historical_error = reported - pre_release_estimate
historical_error_percent = historical_error / abs(pre_release_estimate)
```

Use absolute differences for zero, near-zero, or sign-changing values. Do not
infer revision momentum from two observations with different contributors or
different fiscal periods.

## Validation and reconciliation

- Every estimate has source, timestamp, period, basis, currency, and sample scope.
- Guidance and consensus remain distinct.
- Revision snapshots use a stable definition and contributor universe.
- Missing history is not extrapolated.
- Displayed low, high, center, breadth, and revision measures reconcile to the
  underlying dated estimate rows and their contributor counts.

## Scenario interpretation and limitations

Separate level, direction, breadth, and dispersion. Rising estimates with narrow
dispersion convey a different signal from a higher mean driven by one outlier.
Historical accuracy describes this source and company history; it is not a
guarantee of the next result. Explain whether revisions reflect new disclosure,
scope changes, macro assumptions, or an unidentified cause.

Use decision scenarios only after the estimate identity is stable. Show how a
supported revision changes operating or valuation conclusions, and keep an
unchanged-estimate case. Do not treat revision momentum or historical accuracy
as a guaranteed future outcome.

## Evidence-bearing output requirements

Return the current estimate curve, revisions, breadth, dispersion, growth,
historical accuracy, guidance comparison, decision implications, uncertainty,
and source gaps. Each estimate and derived measure states period, basis,
currency, source population, timestamp, and calculation inputs.
