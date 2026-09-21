# SEPA framework analysis

Apply the SEPA trend framework to verified price history and cited company
facts. The result is a transparent criteria assessment, not a buy or sell
signal.

## Runtime path

- Use `market_quote_history` once for the longest required security and
  benchmark window.
- Use `web_search` for dated earnings, sales, margins, float, ownership, and
  company-catalyst facts from identifiable public sources.
- Use structured `analysis_exec` for moving averages, slope, range position,
  relative returns, volatility contraction, pivot and risk levels, and
  position-size illustrations.

Resolve searchable reads by exact `tool_search` and `use_tool`. Pass only
current-turn `{name, selection, evidence_ref}` inputs. Choose `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read values with
`$VESTRY_DATA_DIR`, and publish answerable results with `$VESTRY_RESULTS_PATH`. Include unit,
currency where applicable, precision, rounding, observation window, criterion,
and scenario scope; the runtime binds the complete inherited data manifest and execution receipt.

## Method references

- `references/trend-template.md` — trend conditions.
- `references/stage-analysis.md` — price-cycle classification.
- `references/patterns.md` — consolidation-pattern heuristics.
- `references/fundamentals.md` — sourced growth and quality checks.
- `references/entry-rules.md` — pivot and risk framework.
- `references/position-sizing.md` — scenario sizing.
- `references/market-environment.md` — benchmark context.

List every criterion as pass, fail, or unavailable. If volume, benchmark, or
fundamental evidence is missing, leave that criterion unassessed rather than
inferring it from price alone.
