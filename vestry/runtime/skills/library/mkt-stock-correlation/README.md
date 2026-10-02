# Stock correlation

Measure historical co-movement among explicitly selected securities using one
aligned observation window.

## Runtime path

- Require named tickers, or use `web_search` to construct a cited peer universe
  from business, industry, geography, and listing facts.
- Fetch the selected securities once through `market_quote_history` using the
  widest common lookback and period grain required.
- Use `market_fx_rates` only for a current point-in-time conversion. A
  historical common-currency return requires a complete source-preserved FX
  series; otherwise keep returns in local currency or mark them unavailable.
- Use structured `analysis_exec` for date alignment, returns, Pearson or
  Spearman correlation, rolling windows, lead-lag exploration, clustering, and
  optional registered artifacts.

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring contract for inputs, calculations, results, and citations.

See `references/sector_universes.md` for peer-selection rules. Historical
correlation is not causation and is not a guarantee of future diversification.
