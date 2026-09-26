# Daily stock analysis domain method

## Scope and required inputs

- Resolve every security to issuer, exchange, symbol, security type, trading
  currency, and local exchange calendar. Record the review as-of time and
  whether observations are daily, delayed, or live.
- Require adjusted OHLCV history over one common window, the requested
  benchmark where relative performance matters, and corporate-action metadata
  needed to interpret gaps.
- For each claimed catalyst, require a dated issuer, exchange, regulator, or
  reputable-news source. Record event time, publication time, and whether it
  occurred before, during, or after the relevant trading session.
- Optional inputs are current filings, guidance, consensus observations,
  sector/index history, user watchlist weights, and explicit monitoring
  thresholds. Missing optional fields narrow the review; they are not inferred.

## Canonical domain definitions

- Price return uses one declared adjusted-price basis. Total return additionally
  includes distributions and must not be mixed with price return.
- A daily move is close-to-close unless an alternative interval is named.
  Overnight gap, intraday range, and close location are separate observations.
- A catalyst is a dated event plausibly relevant to the move. Temporal
  coincidence is not causal proof.
- Trend describes direction over a named window; momentum describes the rate
  or persistence of change; volatility describes dispersion. None is a
  recommendation.
- Relative performance compares synchronized returns against the same benchmark
  and currency basis. Cross-market comparisons must respect non-overlapping
  sessions.

## Ordered analysis workflow

1. Resolve identifiers, calendars, currency, adjustment policy, benchmark, and
   the widest required history window.
2. Validate chronology, duplicates, missing sessions, OHLC consistency, volume
   units, and corporate-action discontinuities.
3. Calculate the latest move, multi-window returns, trend, momentum, realized
   volatility, drawdown, volume context, and benchmark-relative return from the
   same frozen observations.
4. Build a dated event timeline and classify each item as company-specific,
   industry, macro, regulatory, or technical context.
5. Link explanations only where timing and substance fit the observed move;
   list plausible competing explanations when attribution is not unique.
6. Compare names using common windows and definitions, then identify outliers,
   common-factor moves, and watch conditions.
7. Finish with what changed, what remains uncertain, and the next dated evidence
   that could confirm or contradict the interpretation.

## Formulas and decision rules

- Simple return: r_t = P_t / P_(t-1) - 1.
- Cumulative return: product of (1 + r_t) over the window, minus 1.
- Log return: ln(P_t / P_(t-1)); use consistently for volatility work.
- Annualized realized volatility: sample standard deviation of periodic returns
  multiplied by the square root of periods per year appropriate to the market.
- Drawdown at t: P_t / running_max(P through t) - 1; maximum drawdown is the
  minimum drawdown in the window.
- Relative return: security cumulative return minus synchronized benchmark
  cumulative return. State whether FX is hedged or translated.
- Volume ratio: current volume divided by the average volume over a declared
  prior window. Do not label it unusual without a comparison distribution.
- Moving averages and indicator parameters are declared inputs. A crossover is
  recorded only on the first bar where ordering changes, not on every later bar.
- Rank cross-ticker results only after aligning dates, currencies, return basis,
  and missing-data policy.

## Validation and reconciliation

- Enforce low <= open/close <= high, nonnegative volume, ascending unique
  timestamps, and sufficient warm-up history for every reported statistic.
- Reconcile adjusted and unadjusted series against splits, dividends, symbol
  changes, and exchange notices. Never interpret a mechanical adjustment as a
  market move.
- Match event timestamps to exchange timezone and session boundaries. Do not use
  an article published after the move as evidence that traders knew it earlier.
- Recalculate table totals, rankings, returns, and chart values from the same
  series; sampled displayed values must match the underlying result.
- Treat absent bars, suspended trading, stale quotes, and incomparable listing
  sessions explicitly rather than filling them as zero returns.

## Scenario interpretation and limitations

- Base interpretation uses observed prices and confirmed events. Alternative
  explanations should vary one named premise at a time, such as benchmark
  choice, adjustment basis, event attribution, or lookback window.
- Daily data cannot establish intraday sequencing, order flow, options activity,
  or execution quality. Price and volume alone cannot prove sentiment, insider
  activity, or causality.
- Short samples make volatility, trend, and rank unstable. Cross-market results
  are sensitive to holidays, FX, and asynchronous closes.
- Historical reactions and technical patterns are conditional context, not
  probabilities of future returns unless a documented out-of-sample method is
  supplied.

## Evidence-bearing output requirements

- Provide an as-of line and a compact per-security table with identifier,
  exchange, currency, observation time, latest price, return windows, benchmark
  delta, volatility/drawdown context, and source period.
- Separate observed facts, calculated results, sourced event explanations, and
  analyst interpretation. Attach dates and citations to every catalyst.
- State adjustment basis, benchmark, windows, annualization convention,
  missing-data treatment, and any unavailable input.
- Include material counter-evidence and alternative explanations, then end with
  monitoring items tied to named future events or observable thresholds.
- Any chart or artifact must share the table's values, units, dates, and source
  lineage; do not add uncited targets, signals, or price forecasts.
