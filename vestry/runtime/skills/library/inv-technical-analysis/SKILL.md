---
name: inv-technical-analysis
display_name: Technical analysis
version: "2"
priority: 58
description: "Analyze evidenced price and volume history with reproducible trend, momentum, volatility, level, and multi-timeframe calculations."
when_to_use: "Use for technical trend, momentum, support/resistance, volatility, chart-pattern, volume-profile, or trade-setup analysis of a public security."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Technical analysis

## Required domain method

Read [domain-method.md](domain-method.md) before calculating or interpreting
technical evidence. It is mandatory and owns price-series definitions,
indicator formulas, multi-timeframe ordering, validation, limitations, and
evidence output.

Confirm the security, venue, currency, as-of time, adjusted/unadjusted price
basis, requested horizon, trading style, and benchmark. Fetch one widest required
window with `market_quote_history`; derive shorter windows from that immutable
history. Use `market_macro_indicators` only for an explicitly requested dated
market context. Use `web_search` for cited corporate actions, exchange-calendar
facts, or catalysts that are absent from canonical observations. Never invent a
live quote, intraday bar, option-flow reading, or event.

## Analysis workflow

Use `analysis_exec` to align sessions, validate OHLCV fields, handle missing
bars, and calculate only indicators supported by the supplied frequency and
history:

- returns, drawdowns, rolling volatility, true range and ATR;
- SMA/EMA structures, MACD, RSI, stochastic, ROC, ADX, Bollinger bands, VWAP,
  OBV, accumulation/distribution, and relative strength;
- objective support/resistance candidates from pivots, repeated tests, gaps,
  volume concentration, anchored ranges, and Fibonacci levels when requested;
- multi-timeframe trend alignment, breakout/retest conditions, volume
  confirmation, and explicit invalidation levels;
- volume profile, POC, value area, HVN/LVN, Ichimoku, or pattern geometry only
  when the available observations support the calculation.

Document each window, warm-up period, parameter, adjustment policy, and missing
data treatment. A named chart pattern is a hypothesis: show the dates, boundary
logic, confirmation condition, target method, and invalidation rather than
asserting it from visual intuition. Do not infer options flow, dark-pool activity,
gamma exposure, max pain, or implied volatility from underlying prices. If no
canonical or cited observation exists for such a field, state that it is
unavailable.

## Decision framing

Report the primary trend, momentum and volatility regime, key levels, volume
confirmation, relative-strength context, and agreement or conflict across
timeframes. A setup must include entry condition, invalidation/stop logic,
target method, risk/reward, horizon, and the evidence date. Distinguish observed
facts, calculated indicators, pattern hypotheses, and trading judgments. Avoid
guarantees and explain gap, slippage, liquidity, event, and parameter sensitivity.

For a requested chart or table file, create it only in the analysis workspace
with `$VESTRY_OUTPUTS_DIR`, validate that plotted values equal emitted values, and
expose it with `$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable capabilities
by exact `tool_search` and `use_tool`. Pass only needed inputs shaped as
`{name, selection, evidence_ref}` to `analysis_exec`, choosing `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor` for canonical symbol, venue,
currency, frequency, adjustment, and time semantics. Publish derived results
with `$VESTRY_RESULTS_PATH`, including unit, currency when applicable, precision, rounding,
window, parameters, and comparison scope. The runtime binds the complete
complete inherited data manifest and execution receipt explicitly. Continue running work with `analysis_write`. Never
install packages, read private storage, or call an
external provider from Python. Missing required history remains unavailable.
