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

Resolve searchable reads through exact `tool_search` and `use_tool`. Analysis
receives only current-turn `{name, selection, evidence_ref}` inputs. Choose
`value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Read them with
`$VESTRY_DATA_DIR`, and publishes values with `$VESTRY_RESULTS_PATH`. Include unit, currency,
precision, rounding, market session, timestamp, observation window, and scenario
scope; the runtime binds the complete inherited data manifest and execution receipt.

See `references/liquidity_reference.md` for formulas and interpretation gates.
Never infer a live spread or order-book depth from closing prices, and never
present a heuristic impact estimate as an executable quote.
