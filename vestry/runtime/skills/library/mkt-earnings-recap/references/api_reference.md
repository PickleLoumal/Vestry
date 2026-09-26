# Earnings recap input reference

This reference defines the source, alignment, and calculation contract for a
post-earnings review.

## Evidence set

Capture through `web_search`:

- issuer release and filed statements for the reported fiscal period;
- presentation and management commentary;
- prior-period comparable values on the same accounting basis;
- the company's prior guidance, including issue date and range; and
- any external expectation captured before the release, with publisher,
  timestamp, forecast period, unit, currency, and sample definition when known.

Fetch `market_quote_history` once for a window covering the last unaffected
close, first tradable post-release session, and any longer reaction window the
user requests. State the exchange calendar and whether the release occurred
before open, during session, or after close.

## Alignment rules

- Match fiscal quarter to fiscal quarter, not table position.
- Keep GAAP and non-GAAP measures separate.
- Normalize scale and currency before arithmetic.
- Treat restated values as a distinct source revision.
- Separate reported facts, guidance, external estimates, and derived values.
- Mark a missing expectation or price observation unavailable.

## Structured calculations

Use `analysis_exec` with current-turn
`{name, selection, evidence_ref}` inputs. Choose `value`, `record`, or
`result` for the required evidence shape:

```text
year_over_year_growth = (reported - prior_comparable) / abs(prior_comparable)
margin = component / revenue
surprise = reported - estimate
surprise_percent = (reported - estimate) / abs(estimate)
guidance_midpoint = (guidance_low + guidance_high) / 2
event_return = post_event_price / last_unaffected_price - 1
```

For zero or sign-changing denominators, emit an absolute difference or mark the
percentage unavailable. Read every input through `$VESTRY_DATA_DIR`, then publish
answerable results through `$VESTRY_RESULTS_PATH` with unit, currency, precision,
rounding, fact period, and comparison relation. The runtime binds the complete
the complete inherited data manifest and execution receipt.

## Output structure

- reported headline metrics and comparable-period changes;
- guidance versus the prior company range;
- separately attributed expectation comparisons;
- cash-flow, balance-sheet, and accounting-scope changes;
- clearly timed market reaction; and
- evidence-backed management explanations and remaining uncertainties.
