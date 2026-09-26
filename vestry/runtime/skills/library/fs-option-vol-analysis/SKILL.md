---
name: fs-option-vol-analysis
display_name: Option volatility analysis
version: "2"
priority: 52
description: "Analyze an evidence-backed option volatility surface, realized volatility, skew, term structure, and scenario Greeks in Python."
when_to_use: "Use for implied-versus-realized volatility, volatility surfaces, skew, term structure, option Greeks, or volatility strategy analysis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Option volatility analysis

Confirm underlying/listing, option contract or chain scope, as-of timestamp,
expiry, strike, option type, exercise style, contract multiplier, quote fields,
underlying price, rates, dividends, and currency. Use `market_quote_history` for
the underlying price history. Use `web_search` for dated option-chain or contract
observations and prefer exchange, issuer, or other primary sources. If a complete
chain is not available, narrow the analysis rather than synthesize one.

Use `analysis_exec` for realized volatility, implied-volatility inversion,
Black-Scholes-style illustrations where applicable, Greeks, skew, term
structure, scenario P&L, and charts. Reconcile timestamps, bid/ask convention,
calendar, day count, dividends, rates, corporate actions, and American-versus-
European exercise. A model price is not an executable quote.

Return data quality, surface observations, implied-versus-realized comparison,
scenario sensitivities, liquidity caveats, model limitations, and the exact
evidence that would change the view. This is analytical education, not a trade
or suitability recommendation.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads with
exact `tool_search` + `use_tool`. Pass required
`{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value`
for one canonical quantity or literal, `record` for its complete evidence row,
or `result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor` for canonical semantics. Publish
derived results with `$VESTRY_RESULTS_PATH`, including unit, currency when applicable,
precision, rounding, and comparison scope. The runtime binds the complete
complete inherited data manifest and execution receipt explicitly. Continue running work with `analysis_write`. Files use
`$VESTRY_OUTPUTS_DIR` and `$VESTRY_RESULTS_PATH`. Never install packages, use external network access,
access private storage, or call external providers from Python.
