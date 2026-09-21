# Earnings preview domain method

## Scope and required inputs

Confirm the issuer, security, fiscal quarter/year, reporting currency,
GAAP/non-GAAP basis, reporting date, and whether the release is before or after
market. Treat the issuer calendar or exchange notice as the event-date owner.

Build four separate evidence groups:

1. reported history from filings and prior earnings releases;
2. current management guidance with its original date and range;
3. external expectations with provider, sample/basis, and timestamp; and
4. dated market-price history for pre-event context and prior reactions.

Never turn a headline, stale estimate, or incomplete snippet into consensus.

## Canonical domain definitions

- Reported history, current management guidance, external expectations, and
  analyst scenarios are different objects and must never be merged unlabeled.
- A comparable period uses the same fiscal scope, accounting basis, currency,
  and continuing operations. An earnings surprise exists only after the event.
- The unaffected market price is the last price formed before the release became
  public. Prior event reactions describe historical volatility, not direction.

## Ordered analysis workflow

1. Normalize comparable quarters for fiscal calendar, discontinued operations,
   acquisitions, currency, and accounting-basis changes.
2. Summarize revenue, EPS, gross/operating margin, cash flow, and the few
   business-specific KPIs that management itself uses.
3. Compare external expectations with management guidance without merging them.
4. Build a same-basis historical beat/miss table and record whether each event
   was before or after market.
5. Identify the variables that would change the forward thesis: volume versus
   price, backlog or bookings, churn/retention, segment mix, margin drivers,
   working capital, capex, and revised guidance.
6. Construct downside/base/upside cases only from explicit assumptions.

## Formulas and decision rules

```text
year_over_year_growth = current_period / comparable_prior_period - 1
sequential_growth = current_period / immediately_prior_period - 1
guidance_midpoint = (guidance_low + guidance_high) / 2
expectation_vs_guidance_midpoint = expectation / guidance_midpoint - 1
historical_surprise = (reported - expectation) / abs(expectation)
beat_rate = comparable_beats / comparable_events
```

For negative or near-zero denominators, report absolute variance instead of a
misleading percentage. A historical beat rate is context, not a forecast.

## Validation and reconciliation

- Every estimate carries period, basis, source, and timestamp.
- Guidance is not mislabeled as consensus and vice versa.
- Prior-quarter comparisons use a comparable scope.
- Price windows do not include information unavailable at the measurement time.
- Guidance ranges, estimate ranges, and analyst scenarios reconcile to their
  separately displayed source observations and assumptions.

## Scenario interpretation and limitations

State the exact assumptions behind each case and show sensitivity to the two or
three variables with the largest earnings impact. Do not predict a stock move
from an earnings case; prior event reactions may illustrate volatility but do
not establish direction.

## Evidence-bearing output requirements

Return event facts, expectation and guidance tables, historical track record,
key KPI watchlist, explicit scenarios, likely interpretation pivots, evidence
gaps, and a concise checklist for the release. Every number states period,
basis, currency, source or assumption status, and timestamp; derived comparisons
identify their displayed inputs and formula.
