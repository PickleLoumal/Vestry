# SEPA framework domain method

## Scope and required inputs

Fix the security, as-of date, price/volume window, benchmark, planned entry,
maximum loss, and holding horizon. The framework needs sufficient history for
200-day averages and 52-week tests. Mark volume, relative strength, earnings,
sales, float, or catalyst criteria unavailable when the corresponding evidence
is absent.

## Canonical domain definitions

- Stage analysis describes the relationship among price structure and moving-
  average direction; it is not a trade instruction.
- The trend template is eight independently assessed criteria on one as-of date.
- A base, pivot, breakout, stop, and invalidation level are distinct. Position
  size is constrained by a stated loss budget and stop distance.
- Technical observations, fundamental issuer facts, market-environment evidence,
  user-planned trade terms, and derived calculations remain separate.

## Ordered analysis workflow

**Stage analysis.** Classify the current structure before looking for an entry:

- Stage 1: basing after a decline, flattened long average, no established uptrend.
- Stage 2: price above rising medium/long averages with higher highs and lows.
- Stage 3: topping/distribution, flattening averages, failed breakouts.
- Stage 4: price below declining averages with lower highs and lows.

Only Stage 2 is normally eligible for a SEPA breakout assessment. A label is a
framework result, not a buy instruction.

**Trend template.** Evaluate each condition as pass, fail, or unavailable using
one stated window:

1. price above the 150-day and 200-day moving averages;
2. 150-day average above the 200-day average;
3. 200-day average rising over a material lookback;
4. 50-day average above both 150-day and 200-day averages;
5. price above the 50-day average;
6. price sufficiently above the 52-week low;
7. price reasonably near the 52-week high; and
8. relative-strength evidence meets the explicitly chosen threshold.

Do not invent the eighth test when benchmark or RS data is unavailable.

**Fundamentals and pattern.**

Review earnings and sales acceleration, margins, return metrics, estimates,
institutional demand, float, and a dated catalyst only when sourced. Technical
criteria do not substitute for missing fundamental facts.

For a VCP, test successive contraction in price volatility, tightening volume,
fewer weak holders, and a clear pivot. Other bases must define their boundary,
pivot, duration, and invalidation. A chart shape alone is insufficient.

**Entry assessment.** Assess breakout quality from price through pivot, volume
versus a comparable average, close location, market environment, and immediate
overhead supply.

## Formulas and decision rules

```text
risk_per_share = planned_entry - stop
position_size = allowed_portfolio_loss / risk_per_share
reward_risk = plausible_reward / risk_per_share
```

Require a positive risk distance and state gap/slippage risk. Treat pyramiding
and trailing stops as user-selected scenarios, not automatic actions.

## Validation and reconciliation

All moving averages, 52-week levels, relative returns, contractions, and volume
comparisons must use disclosed aligned windows. The eight-condition table must
match the calculated observations. Position size times risk per share must
reproduce the displayed scenario loss, with currency, multiplier, and slippage
treatment stated.

## Scenario interpretation and limitations

Use alternative entry, stop, slippage/gap, volatility, and market-regime cases to
show how the loss budget and invalidation change. Unavailable volume, benchmark,
fundamental, or catalyst evidence remains unassessed. A historical pass count,
pattern label, or favorable reward/risk ratio does not establish future return.

## Evidence-bearing output requirements

Return stage, eight-condition table, fundamental availability, pattern and pivot,
breakout-quality tests, entry/stop/position-size illustration, market environment,
invalidation conditions, and monitoring checklist. State explicitly that the
framework is descriptive and historical, not a trade guarantee. Every observed
criterion states source, as-of date, window, benchmark, and pass/fail/unavailable
status; every planned level is labeled as a user or scenario assumption.
