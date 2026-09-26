# ETF premium and discount

Compare an ETF's market price with a timestamp-compatible NAV observation and
explain only the portion supported by current evidence.

## Runtime path

- Use `market_quote_history` for the ETF market price.
- Use `web_search` for dated NAV, indicative value, creation/redemption, and
  market-structure facts from the fund sponsor, exchange, or another clearly
  identified public source.
- Use structured `analysis_exec` for premium or discount, period-change
  decomposition, sensitivities, and optional comparison tables.

Resolve searchable reads through exact `tool_search` and `use_tool`. Analysis
receives only current-turn `{name, selection, evidence_ref}` inputs. Choose
`value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Read them with
`$VESTRY_DATA_DIR`, and publishes values with `$VESTRY_RESULTS_PATH`. Each output declares
unit, currency, precision, rounding, timestamp, share class, and comparison
scope; the runtime binds the complete inherited data manifest and execution receipt.

- `references/etf_premium_reference.md` defines the core comparison contract.
- `references/gamma_squeeze_reference.md` defines the evidence required before
  discussing option-hedging pressure.

A stale closing NAV is not a live indicative value. When timestamps, currency,
or share class do not match, the current premium is unavailable.
