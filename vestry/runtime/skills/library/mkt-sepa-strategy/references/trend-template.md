# SEPA trend template

The trend template is a rule-based description of price strength. Its thresholds
are framework assumptions, not observed facts or guarantees.

## Eight criteria

A conventional template checks:

1. price above the 150-day and 200-day moving averages;
2. 150-day moving average above the 200-day moving average;
3. 200-day moving average rising over a declared comparison window;
4. 50-day moving average above both longer moving averages;
5. price above the 50-day moving average;
6. price materially above the 52-week low;
7. price within a defined distance of the 52-week high; and
8. positive relative strength versus a named benchmark.

Common SEPA threshold examples are at least 30% above the 52-week low, within
25% of the 52-week high, and strong relative performance. Present these as
framework settings and disclose the exact values used.

## Evidence and calculation

Fetch the security and benchmark once through `market_quote_history` with a
window long enough for every moving average and 52-week statistic. If a
proprietary relative-strength rank is used, obtain it from a dated identifiable
source through `web_search`; otherwise compute a transparent benchmark-relative
return.

Use `analysis_exec` with current-turn
`{name, selection, evidence_ref}` inputs. Choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. Read series from
`$VESTRY_DATA_DIR` and emit each moving average, slope, range position,
and relative-return value through `$VESTRY_RESULTS_PATH` with observation window,
precision, rounding, and comparison scope.

Return every criterion as pass, fail, or unavailable. Missing history or
benchmark data is not a failed criterion and must not be inferred.
