---
name: inv-stock-valuation
display_name: Stock valuation
domain: investing
version: "5"
priority: 58
description: "Value a public company with the methods appropriate to its economics, reconcile the resulting ranges, and expose assumption sensitivity."
when_to_use: "Use for DCF, comparable-company, trading-multiple, dividend-discount, residual-income, NAV, football-field, or margin-of-safety analysis."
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

# Stock valuation

## Required domain method

Read [domain-method.md](domain-method.md) before valuing a stock. It is
mandatory and owns method selection, formulas, enterprise/equity bridges,
cross-method reconciliation, sensitivities, limitations, and evidence.

Confirm the issuer/security, share class, valuation date, fiscal calendar,
reporting currency, forecast horizon, requested methods, and peer universe. Use
`web_search` for filed statements, segment facts, debt, cash, diluted shares,
dividends, book value, guidance, peer financials, and any cited external
forecast. Prefer issuer and regulator sources. Use `market_quote_history` for
the dated comparison price, `market_fx_rates` for explicit currency
normalization, and `market_macro_indicators` only for a dated rate or macro
input.

Choose methods for the business rather than forcing every method: DCF for
forecastable cash-generative operations; trading multiples for genuinely
comparable companies; residual income for book-value businesses; dividend
discount for sustainable distributions; and NAV for asset-based structures.
Explain every included and excluded method. External estimates remain
attributed external estimates; do not manufacture consensus or peer medians.

Align the historical inputs and define each forecast scenario. Use `vql_query`
metrics to calculate WACC or cost of equity; derive terminal value; discount
cash flows or residual income; bridge enterprise to equity value; calculate
per-share ranges; apply comparable multiples; build sensitivity and football-
field tables; and calculate scenario-weighted outcomes only when probabilities
are explicit assumptions. Reconcile fiscal periods, reported versus adjusted
measures, currency, net debt, non-operating assets, dilution, stock-based
compensation, and corporate actions. Validate denominator signs, share basis,
terminal-period cash flow, and `discount rate > terminal growth`.

If
methods diverge, explain why instead of hiding the spread in one weighted
number. Requested charts, CSVs, or workbooks are sourced analysis artifacts.
