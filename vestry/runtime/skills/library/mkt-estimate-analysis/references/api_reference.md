# Estimate-series reference

This reference defines how to represent and compare sourced forecasts. It is
provider-neutral and applies to management ranges, analyst consensus summaries,
and individually attributed forecasts.

## Observation contract

Each estimate observation needs:

- issuer and security identity;
- metric identity;
- fiscal period and period end;
- value, low/high range where supplied, unit, currency, and scale;
- GAAP/non-GAAP or other accounting basis;
- source and source authority;
- estimate capture date and retrieval date;
- contributor count or methodology when published; and
- availability or a typed issue.

Do not infer a point estimate from prose that lacks a numeric value. Never merge
different fiscal periods, currencies, or accounting bases merely because their
labels look similar.

## Source routing

Use `web_search` for issuer guidance, regulator filings, and dated third-party
expectations. Preserve the exact source and timestamp. Use
`market_quote_history` only for price context; it is not an estimate source.

When only current and prior consensus snapshots are available, analyze that
explicit pair. Do not present it as a complete revision history.

## Structured calculations

Use current-turn evidence refs in `analysis_exec`:

```text
range_midpoint = (low + high) / 2
range_width = high - low
range_width_ratio = (high - low) / abs(midpoint)
revision_absolute = current_estimate - prior_estimate
revision_percent = revision_absolute / abs(prior_estimate)
forecast_growth = (forecast - comparable_actual) / abs(comparable_actual)
surprise_percent = (actual - pre_event_estimate) / abs(pre_event_estimate)
```

If the source provides a contributor-level series, dispersion may be computed
from those observations. A published high/low range is not enough to claim a
standard deviation.

Load each typed value with `$VESTRY_DATA_DIR`. Publish derived outputs
with `$VESTRY_RESULTS_PATH`, including unit, currency when relevant, precision, rounding,
capture dates, and comparison relation. Declare only the immutable inputs newly
needed by the cell; the runtime binds every result to the complete inherited data manifest and execution receipt.

## Interpretation

Separate:

- management guidance from external estimates;
- level from revision;
- one-period revision from a persistent trend;
- breadth or contributor count from magnitude; and
- actual results from forecasts.

A revision may reflect new information, model changes, accounting changes, or a
shift in contributor mix. Do not assign a cause without dated evidence.
