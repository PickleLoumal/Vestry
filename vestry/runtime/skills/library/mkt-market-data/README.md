# Market data

Retrieve evidence-backed market observations through Vestry's canonical read
tools, then derive temporary analytics in the owned Python analysis runtime.

- Use `market_quote_history` for current quotes, history, performance windows,
  ranges, and chart inputs. Request the widest required period once.
- Use `market_fx_rates` for a current FX cross with a retrieval timestamp.
- Use `market_macro_indicators` only for explicit macroeconomic questions.
- Use `web_search` for public-company, fund, option-contract, estimate,
  ownership, or news facts.
- Use `analysis_exec` for returns, volatility, covariance, drawdowns, rolling
  statistics, transformations, and requested artifacts.

Resolve searchable reads through exact `tool_search` and `use_tool`. Pass only
current-turn `{name, selection, evidence_ref}` inputs, choosing `value`,
`record`, or `result` for the required evidence shape. Read selected JSON with
`$VESTRY_DATA_DIR`, inspect `anchor`, and publish answerable outputs with
`$VESTRY_RESULTS_PATH`; the runtime binds the complete inherited data manifest and execution receipt.

See `references/api_reference.md` for routing and series semantics. Analysis has
no source-fetching or private-data role.
