# Earnings preview input reference

This reference defines the evidence fields and comparisons used by an earnings
preview. It does not define a provider-specific API.

## Source hierarchy

Use `web_search` to capture:

1. issuer-confirmed event date and reporting period;
2. latest filed financial statements and accounting basis;
3. management guidance with issue date, range, currency, and GAAP/non-GAAP
   label;
4. dated external expectations with publisher, sample or methodology when
   disclosed, and forecast period; and
5. prior releases or filings for comparable historical quarters.

Use `market_quote_history` for a single price-history window wide enough to
cover the requested pre-event context and all selected prior event windows.

Do not combine a calendar-year estimate with a fiscal-year result, a GAAP value
with a non-GAAP value, or point-in-time expectations captured on different dates
without an explicit normalization.

## Typed input checklist

For every observation retain:

- company and security identity;
- fiscal quarter or year and period end;
- metric identity such as revenue, diluted EPS, operating margin, or free cash
  flow;
- canonical value, unit, currency, and scale;
- source date, retrieval date, and source authority;
- reported, guided, estimated, or derived status; and
- availability and any projection issue.

A headline that omits the forecast period, unit, or accounting basis is context,
not a numeric input.

## Structured comparisons

Run calculations in `analysis_exec` from current-turn
`{name, selection, evidence_ref}` inputs, choosing `value`, `record`, or
`result` for the required evidence shape:

```text
year_over_year_growth = (current - prior_comparable) / abs(prior_comparable)
guidance_midpoint = (guidance_low + guidance_high) / 2
historical_surprise = (reported - pre_event_estimate) / abs(pre_event_estimate)
event_return = event_window_end / event_window_start - 1
```

Read inputs with `$VESTRY_DATA_DIR`. Use explicit handling when a
denominator is zero or changes sign. Publish each derived result through
`$VESTRY_RESULTS_PATH` with period, comparison relation, unit, precision, and rounding.
The runtime records the complete inherited data manifest and execution receipt.

## Output structure

- confirmed timing and reporting scope;
- management guidance;
- separately attributed external expectations;
- comparable historical performance;
- pre-event price context;
- watch metrics and scenario assumptions; and
- explicit unavailable fields.

Historical reactions describe observations, not a forecast of the next event.
