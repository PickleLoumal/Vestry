# SaaS valuation compression domain method

## Scope and required inputs

Fix the company, observation dates, currency, valuation definition, ownership
basis, and recurring-revenue metric. Private financing valuation, public market
capitalization, and enterprise value are different quantities. ARR, run-rate
revenue, recognized revenue, and bookings are not interchangeable.

For each date record valuation, ARR or other denominator, currency, transaction
or market timestamp, dilution/ownership basis, and source. Do not infer an
undisclosed valuation or ARR from company stage or an uncited benchmark.

## Canonical domain definitions

- Private pre-money value, private post-money value, public market capitalization,
  and enterprise value are different valuation bases.
- ARR is a recurring-revenue run rate under a stated definition; recognized
  revenue, bookings, billings, and total contract value are not substitutes.
- Multiple compression/expansion is the change in a consistent valuation-to-ARR
  ratio. It describes repricing after controlling for denominator growth, not cause.
- Primary capital, secondary liquidity, dilution, and ownership value remain
  separate financing-round effects.

## Ordered analysis workflow

1. Align valuation basis, ARR definition, ownership basis, currency, and dates.
2. Calculate each dated multiple and the exact ARR-growth/multiple-change identity.
3. Reconcile market capitalization to enterprise value or pre-money to post-money
   value where the observation requires it.
4. Build a genuinely comparable public/private peer context on consistent metrics.
5. Test operating, market, financing, and definition-change drivers against dated
   evidence, then build only decision-relevant forward scenarios.

Normalize comparator dates, growth basis, gross margin, profitability, retention,
capital intensity, and public/private status. A peer median is context, not the
target company's correct multiple. Show the unadjusted comparison before any
explicit premium or discount scenario.

For financing rounds, distinguish pre-money and post-money valuation, primary
capital and secondary sales, option-pool changes, and diluted ownership. A higher
post-money value can coexist with substantial multiple compression.

## Formulas and decision rules

```text
multiple_t = valuation_t / ARR_t
valuation_growth = valuation_1 / valuation_0 - 1
ARR_growth = ARR_1 / ARR_0 - 1
multiple_change = multiple_1 / multiple_0 - 1

valuation_1 / valuation_0 =
    (ARR_1 / ARR_0) * (multiple_1 / multiple_0)
```

The identity separates operating growth from multiple expansion/compression
without assigning a cause. Also report the absolute multiple-point change and,
for public companies, reconcile market capitalization to enterprise value when
net debt is material.

## Validation and reconciliation

Reconcile dates, units, valuation basis, currency, ARR definition, net debt,
pre/post-money status, and diluted ownership before calculation. The exact
valuation-growth identity must reproduce the observed endpoint. If an observation
is unavailable, leave the history incomplete rather than back-solving it from a
stage heuristic or desired multiple.

## Scenario interpretation and limitations

Test candidate drivers against dated evidence:

- growth, retention, gross margin, profitability, and cash efficiency;
- interest-rate and risk-premium changes;
- public SaaS comparator repricing;
- financing terms, dilution, liquidity, and company-specific execution; and
- changes in revenue definition or reporting scope.

Use evidence for and against each driver. Correlation with rates, a market selloff,
or a narrative shift is not causal proof.

Build sensitivities over ARR, growth, comparator multiple, net debt, dilution,
and currency when relevant. Keep evidence-based history separate from an
assumption-driven future range. A private-round mark can include rights and
illiquidity differences; a public multiple can change continuously; neither is a
direct forecast of realizable shareholder value.

## Evidence-bearing output requirements

Return a dated observation table, multiple calculations, exact decomposition,
peer context, supported and alternative drivers, forward conditions that would
expand or compress the multiple, uncertainty, and source appendix. Every external
observation states its source, timestamp, basis, currency, and ownership scope;
every scenario value is labeled as an assumption-derived result.
