---
name: fs-swap-curve-strategy
display_name: Swap-curve strategy
domain: finance
version: "6"
priority: 52
description: "Analyze public swap, government, and inflation-curve observations with explicit conventions and traceable Python calculations."
when_to_use: "Use for swap-curve shape, swap spreads, nominal and real-rate decomposition, steepener or flattener structures, butterflies, or cross-currency curve comparison."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Swap-curve strategy

Establish currency, as-of time, floating index, collateral or discounting basis,
fixed-leg convention, and requested tenors. A curve point is usable only when
its instrument, tenor, quote unit, timestamp, and source are explicit. Do not
combine differently dated or differently collateralized curves as one snapshot.

Use `web_search` for public swap-rate, government-yield, inflation-breakeven,
central-bank, and methodology observations, preferring central banks, debt
offices, statistical agencies, exchanges, and other primary sources. Use
`market_macro_indicators` only for its current macro bundle and never describe
it as a full curve. Use `market_quote_history` only for listed rate instruments
or benchmark proxies; a bond ETF or futures price is not itself a yield or swap
rate. `market_fx_rates` supplies current currency conversion, not swap quotes,
forward curves, or historical FX. When no comparable public observation exists,
return the affected curve section as unavailable.

Use `vql_query` for slope and butterfly spreads between sourced tenors on the same curve.
Use `analysis_exec` to interpolate only under a disclosed method,
calculate slopes and butterflies, compare curves, and build tables or charts.
Calculate a swap spread only from same-date, same-currency, maturity-matched
swap and government observations. Label nominal minus breakeven as an implied
real-rate decomposition rather than an observed real yield. Construct
DV01-neutral legs only when each leg's evidenced DV01 or complete pricing inputs
are available. Carry, roll-down, breakeven, and scenario P&L require an evidenced
forward curve or complete cash-flow and convention inputs; otherwise omit them.

Separate market observations from analytical scenarios. Do not
present a trade recommendation as live or executable when the quote frontier is
partial or stale.
