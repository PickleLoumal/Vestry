---
name: inv-options-analysis
display_name: Options analysis
version: "2"
priority: 58
description: "Analyze options payoff, Greeks, volatility, structures, and risk from explicit contract observations and reproducible Python calculations."
when_to_use: "Use for options payoff, break-even, max gain/loss, Greeks, implied-volatility scenarios, earnings structures, hedges, or strategy comparisons."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Options analysis

## Required domain method

Read [domain-method.md](domain-method.md) before analyzing any option. It is
mandatory and owns contract identity, volatility and Greek definitions, payoff
calculations, reconciliation, scenario limits, and evidence output.

Options are leveraged and can lose the entire premium; uncovered short options
can create losses beyond the initial credit. Keep the analysis educational,
state assignment and liquidity risks, and never imply that a modeled probability
or payoff is guaranteed.

## Inputs and evidence

Confirm the underlying, venue, currency, valuation time, spot price, contract
multiplier, option style, settlement, expiration, and every leg's side, type,
quantity, strike, and premium. For pre-expiry values or Greeks also require a
dated volatility input, risk-free rate, and dividend yield or schedule. Use
`market_quote_history` for the underlying price/history and
`market_macro_indicators` only for a relevant dated public rate. Use `web_search`
for public contract specifications, exchange calendars, dividends, earnings, or
cited chain observations when canonical data is absent.

Do not claim access to a broker, premium flow feed, private chain, or live
terminal. If bid/ask, open interest, chain Greeks, IV surface, term structure,
skew, unusual activity, gamma exposure, or max pain lacks a canonical, user-
provided, or cited public observation, mark it unavailable and omit any strategy
claim that depends on it.

## Analysis workflow

Use `analysis_exec` for:

- per-leg and aggregate expiry payoff, break-evens, bounded or unbounded maximum
  outcomes, capital at risk, return on risk, and scenario grids;
- Black-Scholes-style theoretical values where assumptions fit, with delta,
  gamma, theta, vega, rho, and finite-difference checks;
- realized volatility, IV versus realized-volatility comparisons, IV rank or
  percentile only from a complete evidenced history, expected move, skew and
  term-structure calculations only from evidenced chain observations;
- event-volatility scenarios, time decay, spot/vol/rate sensitivities, early-
  exercise and assignment conditions, and portfolio delta/vega exposure;
- comparisons among calls, puts, verticals, calendars, diagonals, covered calls,
  collars, straddles/strangles, butterflies, and condors using like-for-like
  dates, fills, fees, and contract multipliers.

Separate expiry payoff from pre-expiry theoretical value. State pricing model,
day count, compounding, dividend treatment, American-exercise limitation,
transaction costs, bid/ask assumption, and whether the quoted premium is a user
input, public observation, or hypothetical. Never fill missing strikes or
premiums with convenient defaults.

## Output

Return the evidenced market context, position/strategy definition, payoff and
Greek summary, volatility assessment, scenario table, best/worst cases,
breakevens, assignment/catalyst risks, entry and exit conditions, adjustment
logic, and the observations that remain unavailable. When comparing candidate
structures, rank them against the user's stated directional view, volatility
view, loss limit, liquidity, horizon, and existing exposure rather than naming a
universally optimal trade.

For a requested payoff chart or table file, create it only with `$VESTRY_OUTPUTS_DIR`
inside the analysis workspace, validate it against emitted values, and expose it
with `$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads by
exact `tool_search` and `use_tool`. Pass only required inputs shaped as
`{name, selection, evidence_ref}` to `analysis_exec`, choosing `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read each selected value with
`$VESTRY_DATA_DIR` and inspect `anchor` for symbol, venue, currency,
contract, and time semantics. Publish every derived result with `$VESTRY_RESULTS_PATH`,
including unit, currency when applicable, precision, rounding, leg/scenario,
model assumptions, and comparison scope. The runtime binds the complete workspace
source lineage automatically. Continue running work with `analysis_write`. Never
install packages, read private storage, or call an
external provider from Python.
