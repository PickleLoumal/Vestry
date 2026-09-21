# Earnings recap domain method

## Scope and required inputs

Confirm issuer, security, fiscal period, reporting currency, accounting basis,
release timestamp, and market session. Prefer the filed results and issuer
release, then presentation and prepared remarks or transcript. Use external
expectations only when their source and pre-release timestamp are known.

Keep reported results, prior-period facts, management guidance, external
expectations, and observed market prices as separate records.

## Canonical domain definitions

- Reported results are issuer facts; external expectations are timestamped
  pre-event reference points; guidance is management's forward range.
- A surprise compares like-for-like reported and expected values. A margin change
  is expressed in basis points; a release reaction uses an unaffected price and
  the first comparable post-release observation.
- Observed price movement is not evidence of a specific cause. Reported facts,
  sourced explanations, analyst hypotheses, and calculations remain separate.

## Ordered analysis workflow

1. Normalize the reported period for fiscal-calendar and accounting-scope changes.
2. Compare revenue, EPS, margins, cash flow, and decision-relevant KPIs with the
   same-basis prior period and attributed expectations.
3. Bridge operating changes into price, volume, mix, margin, working-capital,
   and one-time drivers where disclosures support them.
4. Compare new guidance with prior guidance and external expectations.
5. Measure the event-window price reaction from the last unaffected close to
   the first close after the release was public. Adjust the window for before-
   market versus after-market reporting.
6. Separate source-backed explanations from analyst hypotheses.

## Formulas and decision rules

```text
growth = reported_current / reported_comparable - 1
absolute_surprise = reported - expectation
surprise_percent = (reported - expectation) / abs(expectation)
margin = relevant_profit / revenue
margin_change_bps = (margin_current - margin_comparable) * 10_000
guidance_midpoint = (guidance_low + guidance_high) / 2
event_return = post_release_close / unaffected_close - 1
relative_event_return = security_event_return - benchmark_event_return
```

Use absolute variance when an expectation is zero or changes sign. Do not mix
GAAP and adjusted EPS, or gross and net revenue, without an explicit bridge.

## Validation and reconciliation

- Release and estimate timestamps prove the estimate was pre-event.
- Growth and margin comparisons use comparable periods and definitions.
- The reaction window matches the release session and trading calendar.
- Missing consensus fields remain unavailable.
- Revenue, profit, margin, cash-flow, guidance, and event-return bridges reconcile
  to the displayed issuer, expectation, and market observations.

## Scenario interpretation and limitations

Rank what changed by decision relevance: forward guidance, recurring operating
drivers, cash conversion and balance-sheet effects, then one-time accounting
items. A price reaction is an observation. Attribute it to a cause only when a
dated source or clearly labeled comparative hypothesis supports the link.

Alternative interpretations should explain what additional dated evidence would
distinguish them. Do not extrapolate one event reaction into a price forecast or
use incomplete consensus to manufacture a beat/miss label.

## Evidence-bearing output requirements

Return headline outcomes, expectation-versus-result table, operating bridge,
guidance changes, market reaction, supported explanations and alternatives,
risks, monitoring items, and evidence gaps. Each value states source, timestamp,
period, accounting basis, currency, and whether it is observed or derived.
