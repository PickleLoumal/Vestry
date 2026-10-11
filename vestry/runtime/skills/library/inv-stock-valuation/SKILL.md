---
name: inv-stock-valuation
display_name: Stock valuation
domain: investing
version: "3"
priority: 58
description: "Value a public company with the methods appropriate to its economics, reconcile the resulting ranges, and expose assumption sensitivity."
when_to_use: "Use for DCF, comparable-company, trading-multiple, dividend-discount, residual-income, NAV, football-field, or margin-of-safety analysis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Stock valuation

## Required domain method

Read [domain-method.md](domain-method.md) before valuing a stock. It is
mandatory and owns method selection, formulas, enterprise/equity bridges,
cross-method reconciliation, sensitivities, limitations, and evidence output.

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

Use `analysis_exec` to normalize historical inputs; build bear/base/bull
forecasts; calculate WACC or cost of equity; derive terminal value; discount
cash flows or residual income; bridge enterprise to equity value; calculate
per-share ranges; apply comparable multiples; build sensitivity and football-
field tables; and calculate scenario-weighted outcomes only when probabilities
are explicit assumptions. Reconcile fiscal periods, reported versus adjusted
measures, currency, net debt, non-operating assets, dilution, stock-based
compensation, and corporate actions. Validate denominator signs, share basis,
terminal-period cash flow, and `discount rate > terminal growth`.

Return business and method rationale, sourced inputs, forecast assumptions,
method-by-method valuation, enterprise-to-equity bridge, per-share range,
sensitivity, cross-method reconciliation, current-price comparison, terminal-
value concentration, risks, invalidation conditions, and evidence appendix. If
methods diverge, explain why instead of hiding the spread in one weighted
number. Requested charts, CSVs, or workbooks are sourced analysis artifacts.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
