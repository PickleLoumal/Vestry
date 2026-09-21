# Comparable-company valuation method

## Scope and required inputs

Define the subject, valuation date and time, reporting currency, security and
share class, business and segment boundary, geography, peer-selection criteria,
and the valuation question. For every company collect dated price and diluted
shares, cash, debt and debt-like claims, non-controlling interest, investments
or other enterprise-value adjustments, and the operating measures required by
the selected multiples. Each measure needs fiscal period, LTM/NTM status,
reported or adjusted basis, unit, currency, and source.

## Canonical domain definitions

- Equity value belongs with equity metrics such as net income, EPS, and book
  value. Enterprise value belongs with pre-financing metrics such as revenue,
  EBIT, EBITDA, and unlevered free cash flow.
- `Enterprise value = equity value + debt and debt-like claims + non-controlling
  interest + preferred claims - cash and non-operating investments`, adjusted
  only for evidenced items.
- LTM is the latest consistently assembled reported twelve-month period. NTM is
  the next twelve months of dated external estimates; it is not a generic
  annual forecast.
- A comparable company shares relevant business economics, growth, margins,
  capital intensity, geography, risk, and accounting basis. Sector labels alone
  do not establish comparability.
- Negative or near-zero denominators make many multiples not meaningful; they
  are not coerced to zero or included in summary statistics.

## Ordered analysis workflow

1. State the valuation question and select operating and valuation metrics that
   answer it.
2. Build a candidate peer universe and document inclusion, exclusion, and any
   tiering for diversified or imperfect peers.
3. Align prices to the valuation date and normalize currency, units, fiscal
   calendars, leases, acquisitions, discontinued operations, and
   reported/adjusted definitions.
4. Construct and reconcile the enterprise-value bridge for every company.
5. Assemble historical and forward operating metrics without duplicating one
   raw observation under conflicting definitions.
6. Calculate multiples and relevant operating KPIs, then exclude or flag values
   that are not meaningful.
7. Compute distribution statistics, identify outliers, and test the effect of
   removing each weak peer.
8. Apply supportable peer multiples to the subject's matching metrics, bridge
   enterprise value to equity value, and derive implied per-share ranges.
9. Triangulate the implied range against growth, margin, quality, and risk
   differences rather than choosing the most favorable statistic.

## Formulas and decision rules

- `Market capitalization = aligned price * matching diluted shares`.
- `EV / Revenue = enterprise value / matching revenue`.
- `EV / EBITDA = enterprise value / matching EBITDA`.
- `P / E = equity value / matching net income`, or price divided by matching
  diluted EPS.
- `FCF yield = equity free cash flow / equity value` only when the cash-flow
  definition is after financing; use an enterprise yield for unlevered FCF.
- `Rule of 40 = revenue growth + stated margin`, with the chosen margin named.
- Show minimum, lower quartile, median, upper quartile, and maximum only over
  valid comparable observations; also disclose sample count.
- Implied enterprise value equals selected multiple times the subject's matching
  metric; implied equity and per-share value use the subject's own dated bridge
  and diluted-share basis.

## Validation and reconciliation

Tie equity value to price and diluted shares and every EV adjustment to its
source. Confirm numerator and denominator share the same currency, unit, period,
and accounting definition. Recompute each operating ratio, multiple, percentile,
and implied value; ensure cross-references use one raw metric rather than a
retyped duplicate. Verify the subject's enterprise-to-equity bridge and the
effect of net cash, minority interest, preferred claims, leases, and investments.
Flag stale prices, mixed fiscal periods, duplicate peers, and denominators that
are negative, zero, or distorted by one-time items.

## Scenario interpretation and limitations

Use sensitivity to peer set, metric, percentile, target period, and subject
forecast rather than a single point estimate. Growth or margin normalization
may inform the interpretation, but regression does not repair a poor peer set
or prove causality. Conglomerates, banks, insurers, early-stage losses,
different lease/accounting policies, sparse forward estimates, and market
volatility may require a different metric or wider range. Do not invent NTM
estimates or assume premium/discount without an evidenced reason.

## Evidence-bearing output requirements

Provide the valuation date, peer-selection rationale, normalized operating and
EV tables, multiples with valid sample counts, distribution statistics,
outliers, peer-removal sensitivity, and subject implied valuation bridge. Every
input and output carries entity, period, unit, currency, definition, and source.
Distinguish reported values, outside estimates, user assumptions, and derived
values. A workbook artifact must contain raw observations once, formula-driven
normalizations and multiples, explicit exclusions, valuation formulas, and
reconciliation checks.
