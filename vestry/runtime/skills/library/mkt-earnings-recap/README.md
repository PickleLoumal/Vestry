# Earnings recap

Explain a completed earnings event from issuer disclosures, filed results,
attributed expectations, and a common market-reaction window.

## Runtime path

- Use `web_search` for the earnings release, filed statements, investor
  presentation, and prepared remarks or transcript when available.
- Use only expectations whose source and pre-event timestamp are explicit.
- Use `market_quote_history` for one consistently defined pre/post-event
  price window.
- Use structured `analysis_exec` for growth, margins, surprises, guidance
  comparisons, and event-window returns.

Resolve searchable reads through exact `tool_search` and `use_tool`. Pass only
current-turn `{name, selection, evidence_ref}` inputs. Choose `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read them with
`$VESTRY_DATA_DIR`, and publish derived values with `$VESTRY_RESULTS_PATH`. Include unit,
currency where applicable, precision, rounding, and comparison scope; the
runtime binds the complete inherited data manifest and execution receipt.

See `references/api_reference.md` for field alignment and calculation rules.
Price movement is an observation; causal explanations require dated supporting
evidence.
