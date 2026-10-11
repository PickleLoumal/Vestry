---
name: fs-fx-carry-trade
display_name: FX carry trade
domain: finance
version: "4"
priority: 52
description: "Evaluate FX carry from evidenced spot, forward, rate, volatility, and historical observations with traceable Python calculations."
when_to_use: "Use for FX carry, forward points, interest-rate differentials, carry-to-vol comparisons, tenor selection, or currency-pair scenario analysis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# FX carry trade

Establish pair convention, long and funding currency, direction, tenor,
notional, valuation time, and reporting currency. Keep base/terms orientation
explicit in every formula; never reverse a rate silently.

Use `market_fx_rates` for a current provider-backed spot cross and reciprocal.
Use `market_quote_history` for historical spot only when the exact provider
symbol and direction are known, using one widest required window. Use
`web_search` for dated public forward outrights or points, deposit or policy
rates, implied-volatility observations, contract conventions, and event risk,
preferring central banks, exchanges, and primary market sources. Use
`market_macro_indicators` only when current macro context is explicitly needed.
Current FX crosses are not forward prices, and public rate differentials are not
dealer forward quotes. If a forward, volatility, or dated rate observation is
missing, mark that part of the analysis unavailable.

Use `analysis_exec` to normalize pair direction, annualize evidenced carry,
calculate covered-interest-parity illustrations, align historical observations,
measure realized volatility and drawdown, compare tenors, and run explicit
spot/vol/rate scenarios. Label a parity-derived forward as theoretical, with its
rate and day-count assumptions, and keep it separate from an observed forward.
Calculate carry-to-vol only when carry and volatility share a compatible tenor,
annualization, and percentage basis. Do not infer risk reversal, butterfly, or
tail skew without an evidenced volatility surface. Include bid/ask, roll, and
transaction costs when evidenced; otherwise state that net carry is unavailable.

Report the data timestamp and pair convention, sourced spot/forward/rate/vol
observations, supported carry and risk measures, scenario behavior, missing
inputs, and a conditional position view. Explain that carry can be overwhelmed
by spot depreciation, volatility, liquidity, policy, and funding-basis changes.
Do not present a live entry or sizing recommendation from an indicative or
incomplete quote set.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.