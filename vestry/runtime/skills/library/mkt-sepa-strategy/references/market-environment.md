# Market-environment context

Market context compares the security with named benchmarks and, when available,
breadth or liquidity observations. It is a scenario input, not a universal
on/off switch.

## Evidence

Use `market_quote_history` for explicitly named broad-market or sector
benchmarks with one common window. Use `web_search` for dated breadth,
volatility, policy, or market-structure facts that the canonical price read does
not provide.

Do not infer breadth from a single index or use a remembered index composition.
If the relevant benchmark or breadth observation is unavailable, leave that
dimension unavailable.

## Structured assessment

In `analysis_exec`, compute:

- benchmark position versus declared moving averages;
- moving-average slopes;
- drawdown from the window peak;
- security return relative to the benchmark;
- breadth changes only from sourced breadth inputs; and
- recent setup outcomes only from an explicitly supplied, unbiased sample.

Pass current-turn `{name, selection, evidence_ref}` inputs, read data through
`$VESTRY_DATA_DIR`, and emit diagnostics with `$VESTRY_RESULTS_PATH` including
window, benchmark, unit, precision, rounding, and comparison scope.

## Labels

A framework may label the evidence as constructive, mixed, defensive, or
unavailable. Define the criteria for the label and list disagreements among
trend, breadth, and volatility. Do not turn the label into a trade instruction,
performance promise, or hidden portfolio-allocation rule.
