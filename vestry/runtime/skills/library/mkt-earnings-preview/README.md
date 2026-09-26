# Earnings preview

Prepare a pre-event briefing that separates issuer facts, management guidance,
external expectations, historical results, derived comparisons, and scenarios.

## Runtime path

- Use `web_search` for the confirmed event date, issuer filings and releases,
  guidance, and dated expectation sources. Prefer issuer, regulator, and exchange
  material; identify every third-party consensus source.
- Use `market_quote_history` for pre-event context and consistently defined
  historical reaction windows.
- Use structured `analysis_exec` for growth, guidance midpoints, prior
  beat/miss history, reaction statistics, and transparent sensitivities.

Searchable reads use exact `tool_search` plus `use_tool`. Analysis receives
only current-turn `{name, selection, evidence_ref}` inputs. Choose `value` for
one canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read them with
`$VESTRY_DATA_DIR`,
and publishes answerable values with `$VESTRY_RESULTS_PATH`. Each output declares unit,
currency where relevant, precision, rounding, and comparison scope; the runtime
binds the complete inherited data manifest and execution receipt.

See `references/api_reference.md` for the source and normalization contract.
Missing consensus or guidance remains unavailable rather than being inferred.
