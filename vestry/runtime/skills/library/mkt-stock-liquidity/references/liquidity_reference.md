# Liquidity metrics reference

Liquidity is multidimensional. Report each measured dimension and its evidence
window rather than compressing partial observations into an unexplained score.

## Required source context

Use `market_quote_history` for evidence-backed price history. Use
`web_search` for dated public observations of bid, ask, volume, shares
outstanding or float, exchange session, and order-book or option-chain fields.
For every input retain security identity, currency, timestamp, regular or
extended session, period grain, and source.

A closing price series cannot establish a live spread, depth, or executable
size. An undated average volume cannot be labeled current. When only some inputs
exist, keep availability partial and omit unsupported metrics.

## Spread

```text
midpoint = (ask + bid) / 2
quoted_spread = ask - bid
quoted_spread_percent = quoted_spread / midpoint * 100
```

Require `ask >= bid` and a positive midpoint. The quoted spread is not the
effective spread paid on a completed trade. Do not estimate effective spread
without transaction-level or sourced execution evidence.

## Trading activity

For a window of compatible trading-session observations:

```text
ADV = mean(daily_volume)
ADDV = mean(daily_price * daily_volume)
relative_volume = current_session_volume / comparable_average_volume
volume_cv = stdev(daily_volume) / mean(daily_volume)
share_turnover = daily_volume / shares_outstanding
float_turnover = daily_volume / public_float
```

State the lookback, whether volume is complete for the current session, and
whether turnover uses issued shares or float. Do not mix calendar days with
trading days.

## Amihud illiquidity

```text
amihud = mean(abs(daily_return) / daily_dollar_volume)
daily_dollar_volume = daily_price * daily_volume
```

Exclude or mark observations with non-positive dollar volume; do not silently
replace them with zero. Report the scaling convention if the raw value is
multiplied for readability. Compare securities only over aligned windows and
compatible currencies.

## Square-root impact scenario

A common heuristic is:

```text
impact_fraction = Y * volatility * sqrt(order_size / ADV)
estimated_cost_fraction = quoted_half_spread_fraction + impact_fraction
```

`Y` is an explicit scenario parameter, not a sourced universal constant.
Volatility, ADV, order size, and session must be stated. The model is a
sensitivity illustration; it does not observe order-book resilience or promise
an execution price.

## Options and depth

Analyze option spread only when contract, expiry, strike, bid, ask, multiplier,
open interest or volume, and timestamp come from an identifiable source. Do not
merge contracts or expiries.

Order-book depth requires sourced level and size observations. Trade-size,
market-cap, or volume heuristics may be discussed as proxies, but must not be
reported as measured depth.

## Structured execution

Pass only needed current-turn `{name, selection, evidence_ref}` inputs. Choose
`value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Run them through
`analysis_exec`. Read values with `$VESTRY_DATA_DIR`, validate unit,
currency, session, and window compatibility, and publish each answerable metric
through `$VESTRY_RESULTS_PATH` with precision, rounding, period, and scenario scope. The
call declares only immutable inputs not already present in the workspace, while the runtime
binds every result to the complete inherited data manifest and execution receipt.

A useful output includes source timestamps, measured dimensions, missing
dimensions, a size-participation sensitivity when requested, and limitations.
Avoid universal liquidity grades unless their thresholds and purpose are
explicitly supplied.
