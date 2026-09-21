# SEPA consolidation patterns

Patterns are heuristic descriptions of price and volume structure. They are not
proof of institutional activity or future performance.

## Measurable features

For any candidate pattern, define:

- observation window and prior trend;
- peak, trough, and pivot candidates;
- pullback depths and durations;
- sequence of highs and lows;
- range width and volatility by segment;
- volume trend and breakout-relative volume when sourced; and
- invalidation conditions.

Use `market_quote_history` once for the longest required window. Use
`analysis_exec` to segment swings, calculate contraction depth, moving-average
alignment, volatility, and relative volume. Pass current-turn
`{name, selection, evidence_ref}` inputs and read each series from
`$VESTRY_DATA_DIR`; emit every diagnostic with its window and pattern
scope.

## Pattern definitions

### Volatility contraction pattern

Look for successive contractions whose depth and volatility generally shrink,
often with higher lows and lower volume. A range high may be labeled a pivot.
Irregular or expanding contractions, deteriorating trend, or missing volume
reduce confidence; they do not prove seller or buyer intent.

### Cup with handle

A rounded recovery is followed by a smaller consolidation near the prior high.
Measure cup depth, handle depth relative to the cup, duration, and volume
behavior. Do not classify a sharp V-shaped reversal as equivalent without
stating the deviation.

### Flat base

A relatively narrow consolidation near prior highs. State the maximum range
width and minimum duration assumed by the assessment rather than treating one
threshold as universal.

### Bull flag

A sharp prior advance followed by a shorter, bounded pullback or sideways
consolidation. Measure retracement relative to the preceding move and preserve
the prior-move window.

### High tight flag

A rare extreme-advance variant with a tight subsequent range. Because selection
criteria are sensitive to window and survivorship bias, report the thresholds
and do not attach a success-rate claim without a cited study.

## Output

Return measured features, framework thresholds, pass/fail/unavailable criteria,
and alternative classifications. A pivot or breakout observation is not an
instruction to enter a position.
