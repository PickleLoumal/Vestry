---
name: mkt-options-payoff
display_name: Options payoff analysis
domain: markets
version: "5"
priority: 50
description: "Calculate options strategy payoff and theoretical sensitivity from explicit, evidenced contract inputs."
when_to_use: "Use when the user describes an options position or asks for payoff, break-even, max gain/loss, Greeks, or a payoff chart."
allowed_tools:
  - market_quote_history
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Options payoff analysis

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-options-payoff","resource":"domain-method.md"}`. The companion
domain method is mandatory for method selection, calculations, validation, and
interpretation.

Collect every leg's option type, side, quantity, multiplier, strike, premium,
expiry, and currency. For theoretical values also require valuation time,
underlying price, volatility, rate, and dividend yield. Use `market_quote_history`
for the underlying price; use `web_search` only for dated public contract or macro
facts. Ask for missing position inputs rather than guessing.

Evaluate intrinsic value, premiums and fees per leg with `vql_query` metrics for each expiry spot.
Use `analysis_exec` for piecewise break-even searches, bounded/unbounded extrema,
Black-Scholes valuations, Greeks, large grids and an optional
registered chart artifact. Emit each result with its scenario/leg scope. Distinguish
expiry payoff from pre-expiry model value and disclose model assumptions.
