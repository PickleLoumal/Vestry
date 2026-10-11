---
name: mkt-options-payoff
display_name: Options payoff analysis
domain: markets
version: "3"
priority: 50
description: "Calculate options strategy payoff and theoretical sensitivity from explicit, evidenced contract inputs."
when_to_use: "Use when the user describes an options position or asks for payoff, break-even, max gain/loss, Greeks, or a payoff chart."
allowed_tools:
  - market_quote_history
  - web_search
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

Use `analysis_exec` for expiry payoff, break-evens, bounded/unbounded max outcomes,
Black-Scholes values where appropriate, Greeks, scenario grids, and an optional
registered chart artifact. Emit each result with its scenario/leg scope. Distinguish
expiry payoff from pre-expiry model value and disclose model assumptions.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
