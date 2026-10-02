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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring contract for inputs, calculations, results, and citations.

See `references/api_reference.md` for the source and normalization contract.
Missing consensus or guidance remains unavailable rather than being inferred.
