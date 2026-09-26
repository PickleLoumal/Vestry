# Technical analysis domain method

## Scope and required inputs

- Resolve security, venue, currency, exchange timezone/calendar, as-of time,
  bar frequency, adjustment basis, history window, benchmark, and the user's
  trading horizon.
- Require chronological OHLCV observations with corporate actions and enough
  warm-up history for every requested indicator. Intraday claims require
  intraday bars; volume profile requires price-at-volume or a declared
  approximation.
- Options flow, implied volatility, dealer positioning, breadth, or order-flow
  conclusions require their own timestamped evidence and cannot be inferred
  from underlying OHLCV.
- Indicator parameters, price field, missing-bar policy, support/resistance
  method, and confirmation/invalidation rules are explicit inputs.

## Canonical domain definitions

- Trend is the direction and structure of prices over a named timeframe.
  Momentum is the rate or persistence of change. Volatility is dispersion or
  range. Volume is activity, not directional intent by itself.
- Support and resistance are observed zones produced by a declared method, not
  exact barriers. A breakout requires a close or other explicit confirmation.
- A chart pattern is a geometry hypothesis with boundaries, dates,
  confirmation, target method, and invalidation.
- Multi-timeframe analysis uses the higher timeframe for regime, primary
  timeframe for setup, and lower timeframe for timing. Timeframes remain
  separate rather than being averaged.
- Adjusted and unadjusted prices answer different questions; one basis must be
  used consistently within each calculation.

## Ordered analysis workflow

1. Validate identifiers, calendar, bar frequency, OHLCV integrity, adjustments,
   gaps, missing sessions, and warm-up coverage.
2. Establish higher-timeframe trend from price structure, moving averages,
   relative strength, and volatility regime.
3. Evaluate primary-timeframe momentum, volume confirmation, range or trend,
   and objective support/resistance candidates.
4. Calculate only indicators supported by frequency and history; document
   parameters and first valid observation.
5. Test pattern geometry, breakout/retest, gaps, pivots, volume concentration,
   or Ichimoku relationships with explicit rules.
6. Compare timeframes and benchmark; identify confluence, conflict, entry
   condition, invalidation, target method, and horizon.
7. Stress window and parameter choices, then separate observations,
   calculations, hypotheses, and judgment in the conclusion.

## Formulas and decision rules

- Simple return = P_t / P_(t-1) - 1. True range is the maximum of high-low,
  absolute high-prior close, and absolute low-prior close. ATR is a declared
  smoothing of true range.
- SMA_n is the arithmetic mean of the last n observations. EMA_n uses smoothing
  alpha = 2/(n+1) unless another convention is declared.
- MACD = fast EMA - slow EMA; signal = EMA of MACD; histogram = MACD - signal.
- RSI uses smoothed average gains and losses: RSI = 100 - 100/(1 + RS). Define
  the zero-loss edge case and smoothing convention.
- Bollinger center is a moving average; bands = center +/- k × rolling standard
  deviation. State n, k, and sample/population convention.
- OBV cumulatively adds volume on up closes and subtracts it on down closes.
  Accumulation/distribution and VWAP require their respective price-volume
  inputs and session boundaries.
- Relative strength = cumulative security return / cumulative benchmark return,
  or their difference, under one stated convention.
- Fibonacci levels are arithmetic levels between declared anchors, not evidence
  of causality. Pivot, POC, value area, HVN/LVN, and pattern targets require the
  exact calculation rule and binning method.
- Ichimoku components use declared lookbacks and displacement. Do not plot
  forward-shifted spans as future observations.
- A setup is valid only if entry condition, invalidation, target method,
  risk/reward arithmetic, horizon, and timestamp are all stated. No indicator
  alone creates a recommendation.

## Validation and reconciliation

- Enforce low <= open/close <= high, nonnegative volume, unique ascending bars,
  exchange-session consistency, and no look-ahead values.
- Reconcile splits, dividends, symbol changes, suspended sessions, and adjusted
  versus unadjusted gaps before pattern or return analysis.
- Verify warm-up lengths and indicator values against independent hand samples;
  do not fill unavailable leading observations.
- Confirm higher, primary, and lower timeframes cover the same as-of point and
  use compatible adjustment and timezone semantics.
- Validate support/resistance touches, pattern dates, breakout bars, and target
  arithmetic against the source series. Plotted values must equal tabular and
  emitted values.
- Keep volume-at-price results separate from bar-volume approximations. Reject
  options-flow or dealer-gamma fields without specialized evidence.

## Scenario interpretation and limitations

- Test sensitivity to lookback, frequency, adjustment basis, indicator
  parameters, level-selection method, and benchmark.
- Technical signals are conditional descriptions of historical data. They can
  fail under gaps, news, illiquidity, regime shifts, and crowded positioning.
- Multiple correlated indicators are not independent confirmation. Pattern
  recognition and level strength include model and selection uncertainty.
- Daily data cannot establish intraday sequence or executable fills. Close
  prices omit spread, slippage, market impact, and stop-gap risk.
- Volume profile from aggregated bars, max pain, put/call interpretation, and
  gamma exposure require stronger data than ordinary OHLCV and must be labeled
  unavailable when absent.

## Evidence-bearing output requirements

- State security, venue, currency, as-of time, frequency, adjustment basis,
  history window, benchmark, and all indicator parameters.
- Present trend and volatility regime, momentum, volume, key zones, relative
  strength, multi-timeframe agreement/conflict, and any pattern hypothesis.
- For each setup show entry condition, invalidation, target method, risk/reward,
  horizon, and the bar/date evidence; do not output an order.
- Separate observed bars, derived indicators, pattern hypotheses, and analyst
  judgment. Identify missing warm-up or unsupported specialized data.
- Charts and tables must share source values, dates, units, and adjustment
  basis. End with sensitivity, gap/liquidity/event risks, monitoring conditions,
  and reproducible evidence lineage.
