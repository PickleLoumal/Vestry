# Stock correlation domain method

## Scope and required inputs

Fix the securities, benchmark or peer universe, return frequency, date window,
currency treatment, price field, missing-observation policy, and whether the user
needs static, rolling, rank, lead-lag, or regime analysis. Build peer universes
from a cited taxonomy rather than an uncited ticker list.

Fetch all series over one widest window. Align on common valid timestamps before
calculating returns. Adjusted and unadjusted prices, local-currency and converted
returns, and calendar versus trading-day observations must not be mixed silently.

## Canonical domain definitions

- Return correlation measures co-movement of aligned return observations, not
  similarity of price levels, causation, or guaranteed hedge effectiveness.
- Pearson captures linear co-movement; Spearman captures monotonic rank association.
- Static, rolling, conditional/regime, lead-lag, and cluster results answer different
  questions and retain their own window and sample definition.
- Local-currency and base-currency returns are distinct analytical views.

## Ordered analysis workflow

1. Fix universe, source, price field, return type/frequency, currency view, window,
   and missing-day rule.
2. Fetch the widest common history, align valid timestamps, and compute returns.
3. Calculate the requested pair or matrix with observation counts.
4. Add rolling, regime, lead-lag, or cluster variants only when relevant and keep
   their smaller samples explicit.
5. Test stability across the few window/frequency choices that could change the
   user's decision.

## Formulas and decision rules

```text
simple_return_t = price_t / price_(t-1) - 1
log_return_t = ln(price_t / price_(t-1))
pearson_xy = cov(x, y) / (stdev(x) * stdev(y))
```

Use Pearson for linear return co-movement and Spearman for monotonic rank
relationships or outlier sensitivity. Report coefficient, observation count,
frequency, and window together. Do not compute correlation on price levels as a
substitute for return correlation.

Require overlapping observations and non-zero variance. For cross-currency work,
either compare local returns and label them or convert with aligned FX observations.
A current point FX quote cannot normalize a historical series.

## Validation and reconciliation

- Require enough overlapping observations and non-zero variance.
- State missing-day handling; do not forward-fill returns across closed markets.
- Show sensitivity to window/frequency when the conclusion depends on them.
- Correlation is not causation, hedge effectiveness, or stability.
- Recompute each displayed coefficient from the displayed aligned sample and ensure
  matrix symmetry, unit diagonal where defined, and consistent observation counts.

## Scenario interpretation and limitations

- Static matrix: aligned full-window coefficients and a ranked peer table.
- Rolling correlation: one declared window with dates for regime changes.
- Realized or regime analysis: split only on a predeclared volatility, market,
  or event rule; report the smaller sample sizes.
- Lead-lag exploration: compare shifted returns over bounded lags and correct the
  interpretation for multiple testing. It is exploratory, not predictive proof.
- Clustering: derive distance from the correlation matrix and explain linkage;
  clusters are sample-dependent.

Regime and lead-lag analyses are exploratory. Multiple tested lags/windows increase
false discovery, and a structural break can invalidate the full-window coefficient.
Do not convert historical co-movement into causal or predictive certainty.

## Evidence-bearing output requirements

Return the alignment scope, matrix or pair result, rolling/regime behavior,
outliers and structural breaks, diversification implications, limitations, and
optional scatter/heatmap derived from the same data. Every result states securities,
source, price field, currency view, date window, frequency, missing-data rule,
coefficient method, and observation count.
