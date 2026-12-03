# WACC and discount-rate reference

Discount-rate inputs are dated observations or explicit assumptions. Static
sector tables are useful only as reasonableness checks; they are never a
substitute for sourced company and market facts.

## Input routing

- Use `market_macro_indicators` only as current macro context or a risk-free
  proxy when its returned identity fits the valuation. Otherwise use
  `web_search` for a maturity- and currency-matched official central-bank or
  government-debt source.
- Obtain a dated equity risk premium from an identifiable public source through
  `web_search`.
- Derive beta from an evidence-backed target and benchmark price history from
  `market_quote_history`, or use a cited published beta whose window is known.
- Obtain debt balances, interest expense, tax facts, and capital structure from
  issuer filings or regulator records through `web_search`.
- Use `market_fx_rates` for a current point-in-time conversion into the
  valuation currency. It is not a historical FX series.

Do not use an undated beta, ERP, borrowing rate, or sector label as current
company evidence. If the requested maturity, currency, or observation date is
unavailable, disclose the mismatch or leave the rate unavailable.

## Construction

```text
cost_of_equity = risk_free_rate + beta * equity_risk_premium + explicit_premia
pre_tax_cost_of_debt = normalized_interest_expense / average_interest_bearing_debt
after_tax_cost_of_debt = pre_tax_cost_of_debt * (1 - marginal_tax_rate)
WACC = E/(D+E) * cost_of_equity + D/(D+E) * after_tax_cost_of_debt
```

Use market-value weights when defensible. For material preferred equity or other
financing claims, add separate weighted components. State whether beta is
levered; if peers are used, unlever and relever them consistently.

The perpetual-growth terminal assumption must satisfy:

```text
terminal_growth < WACC
```

It should also be consistent with the currency's long-run nominal growth and
inflation context. A short-lived high-growth forecast is not a defensible
perpetual rate.

## Structured execution

Bind comparable numeric source references or explicitly labeled scenario assumptions in `vql_query`. Publish rate components and WACC with percentage units, observation period, and scenario scope.

At minimum, show the sourced date and currency for the risk-free rate, ERP
source date, beta window or source, debt-cost basis, tax-rate basis, capital
weights, and a sensitivity range. Treat sector ranges only as an explicit
reasonableness comparison.
