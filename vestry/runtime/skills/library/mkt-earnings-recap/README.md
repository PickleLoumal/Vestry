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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring contract for inputs, calculations, results, and citations.

See `references/api_reference.md` for field alignment and calculation rules.
Price movement is an observation; causal explanations require dated supporting
evidence.
