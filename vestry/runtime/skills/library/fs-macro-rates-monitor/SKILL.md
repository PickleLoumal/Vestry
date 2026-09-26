---
name: fs-macro-rates-monitor
display_name: Macro and rates monitor
version: "2"
priority: 52
description: "Build a dated macro and rates assessment from canonical macro context, public primary sources, market histories, and traceable Python calculations."
when_to_use: "Use for macro-cycle monitoring, inflation and labor context, policy outlook, government-curve shape, real-rate decomposition, or financial-conditions assessment."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Macro and rates monitor

Establish geography, currency, business as-of date, requested history, and
comparison basis. Keep release period, publication date, market timestamp,
frequency, seasonal adjustment, nominal/real basis, and revision status
explicit. Do not combine observations from different definitions as one series.

Use `market_macro_indicators` for Vestry's current inflation, risk-free proxy,
and GDP-growth context only; it does not provide historical observations or a
full yield curve. Use `web_search` for dated central-bank decisions, statistical
releases, government yield curves, inflation breakevens, swap observations, and
methodology, preferring central banks, national statistical agencies, debt
offices, and exchanges. Use `market_quote_history` only for exact listed market
instruments; a bond, ETF, or futures price is not itself a yield, policy rate, or
financial-conditions index. Use `market_fx_rates` only for current FX context.
If a canonical or primary observation is missing, call that indicator or curve
section unavailable instead of substituting an uncited estimate.

Use `analysis_exec` to align release periods, calculate changes and growth on
consistent definitions, build curve slopes and butterflies, compare regimes,
decompose nominal yields and breakevens, and create requested tables or charts.
A curve metric requires same-date, same-currency, tenor-matched observations.
Label nominal minus breakeven as an implied real-rate decomposition, not an
observed real yield. Separate current observations, prior releases, consensus
expectations, and model interpretation. Do not infer a central-bank path from
one curve point or translate an instrument price into a rate without an
evidenced contract conversion.

Report data availability and cut-off first, then the macro observation table,
policy facts, curve and inflation measures, historical comparison, overall
regime assessment, and material conflicting signals. Tie every claim to its
country, period, unit, source, and retrieval or release time. Narrow the
narrative when the frontier is partial; do not manufacture a complete dashboard.

## Analysis contract

Resolve searchable reads by exact name with `tool_search` and invoke them with
`use_tool`. Pass only needed current-turn
`{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value`
for one canonical quantity or literal, `record` for its complete evidence row,
or `result` for the full immutable tool result. In Python, call
`$VESTRY_DATA_DIR`, read its `['data']`, and inspect its `['anchor']` for
canonical semantics.
Publish every answerable derived value with `$VESTRY_RESULTS_PATH`, including unit,
currency when applicable, precision, rounding, and `scope_relation="comparison"`
for genuine cross-observation comparisons. The runtime binds the complete
complete inherited data manifest and execution receipt explicitly. Continue running work with `analysis_write`. Never
install packages, query private storage, or call an
external provider from Python.
