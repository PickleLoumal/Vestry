---
name: inv-stock-valuation
display_name: Stock valuation
version: "2"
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

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
must be `{name, selection, evidence_ref}`: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. Current user assumptions require current-turn
evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains `{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source, currency, unit,
entity, fiscal period, and scope semantics. Publish derived values with
`$VESTRY_RESULTS_PATH`, including unit, currency when applicable, precision, rounding,
and comparison scope. The runtime binds the complete inherited data manifest
and execution receipt automatically. Use any installed language or CLI that
preserves the required numerical semantics; Python `decimal` is a suitable
default for exact arithmetic.

Continue a `running` execution with `analysis_write`; use `analysis_write` with `terminate: true` only
when its result is no longer needed. Create files with `$VESTRY_OUTPUTS_DIR` and
expose requested files with `$VESTRY_RESULTS_PATH`. Never install packages, invoke
a shell or external application, access private storage, or call providers
from Python.
