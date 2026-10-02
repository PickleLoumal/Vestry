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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring contract for inputs, calculations, results, and citations.

See `references/api_reference.md` for routing and series semantics. Analysis has
no source-fetching or private-data role.
