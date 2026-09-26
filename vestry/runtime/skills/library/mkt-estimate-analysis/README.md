# Estimate analysis

Analyze management guidance or externally published forecasts without direct
access to a private estimate provider.

## Runtime path

- Use `web_search` for dated, identifiable estimate sources and issuer
  guidance. Record forecast period, currency, accounting basis, source, and
  retrieval date.
- Use `market_quote_history` only when market-price context is requested.
- Use structured `analysis_exec` for range midpoints, dispersion, revision
  momentum, growth comparisons, and normalization across compatible series.

Resolve searchable reads by exact `tool_search` and `use_tool`. Pass only
current-turn `{name, selection, evidence_ref}` inputs. Choose `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read values with
`$VESTRY_DATA_DIR`, and publish results with `$VESTRY_RESULTS_PATH`. Every result declares
unit, currency where applicable, precision, rounding, and comparison scope; the
runtime binds the complete inherited data manifest and execution receipt.

See `references/api_reference.md` for the estimate-series contract. An
incomplete series is reported as partial, not extrapolated into consensus.
