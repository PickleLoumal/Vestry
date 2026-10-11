---
name: fs-option-vol-analysis
display_name: Option volatility analysis
domain: finance
version: "3"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
