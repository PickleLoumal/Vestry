# Stock liquidity analysis

Assess the dimensions of liquidity that the available evidence can actually
support: spread, trading activity, turnover, price impact, and market depth.

## Runtime path

- Use `market_quote_history` for a consistently scoped price history.
- Use `web_search` for dated bid/ask, volume, shares outstanding or float,
  exchange session, options observations, and order-book facts from identifiable
  public sources.
- Use structured `analysis_exec` for normalized spreads, average dollar
  volume, turnover, Amihud illiquidity, participation, and labeled impact
  heuristics.

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring contract for inputs, calculations, results, and citations.

See `references/liquidity_reference.md` for formulas and interpretation gates.
Never infer a live spread or order-book depth from closing prices, and never
present a heuristic impact estimate as an executable quote.
