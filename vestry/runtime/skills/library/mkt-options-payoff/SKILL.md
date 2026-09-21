---
name: mkt-options-payoff
display_name: Options payoff analysis
version: "2"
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

Resolve searchable reads by exact name with `tool_search` and invoke them with
`use_tool`. Use only evidence-backed or current-turn user inputs. Pass only needed
`{name, selection, evidence_ref}` inputs (choose `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result) to `analysis_exec`, read the typed value with
`$VESTRY_DATA_DIR`, and publish results with `$VESTRY_RESULTS_PATH` including unit,
currency when applicable, precision, rounding, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue running work
with `analysis_write`. Use `$VESTRY_OUTPUTS_DIR` and `$VESTRY_RESULTS_PATH` for a requested
chart or table file. Do not depend on runtime package installation or run shell commands, query private
storage, or call an external provider from Python.
