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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring contract for inputs, calculations, results, and citations.

See `references/api_reference.md` for the estimate-series contract. An
incomplete series is reported as partial, not extrapolated into consensus.
