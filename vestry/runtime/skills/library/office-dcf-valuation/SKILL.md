---
name: office-dcf-valuation
display_name: DCF valuation
domain: finance
version: "3"
priority: 56
description: "Build an evidence-backed discounted-cash-flow valuation with reproducible projections, enterprise-to-equity bridge, sensitivities, and optional spreadsheet artifact."
when_to_use: "Use for DCF valuation, WACC, terminal value, implied per-share value, scenario analysis, or a sourced valuation workbook."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# DCF valuation

## Required domain resource

Read `domain-method.md` in full before collecting valuation inputs, selecting a
DCF structure, calculating a result, or authoring the workbook artifact.

Confirm the company/security, valuation date, fiscal calendar, reporting
currency, forecast horizon, DCF method, and requested scenarios. Use
`web_search` for filed revenue, operating profit, taxes, depreciation,
capital expenditure, working capital, debt, cash, diluted shares, segment
facts, management guidance, and any cited external assumption. Prefer issuer,
regulator, exchange, and government sources. Use `market_quote_history` for a
dated comparison price, `market_fx_rates` for explicit currency normalization,
and `market_macro_indicators` only for a dated macro input.

Use `analysis_exec` to normalize historical periods and units; derive operating
drivers; project revenue, margins, taxes, reinvestment, and unlevered free cash
flow; calculate WACC; calculate Gordon-growth and/or exit-multiple terminal
value; discount cash flows; bridge enterprise value to equity value; derive
per-share value; and run bear/base/bull plus two-dimensional sensitivities.
Every formula must be reproducible from named inputs.

Reconcile reported versus adjusted measures, instant versus duration facts,
share-count basis, net debt, currency, signs, terminal-period cash flow, and
`WACC > terminal growth` before publishing. Separate reported observations,
user assumptions, external benchmarks, formulas, and outputs. Do not silently
apply industry defaults, extrapolate missing history, or hide terminal-value
concentration. If a required input is unavailable, omit the unsupported method
or present an explicitly assumption-driven range.

Return the valuation summary, historical drivers, assumptions, projected free
cash flow, WACC, terminal value, enterprise-to-equity bridge, per-share value,
sensitivity tables, reconciliation checks, risks, and evidence appendix. For a
requested workbook, generate one sourced `.xlsx` through `$VESTRY_OUTPUTS_DIR` using
installed Python libraries, include inputs/formulas/checks/sensitivities,
validate it in the same execution, and expose it with `$VESTRY_RESULTS_PATH`.
The Skill owns no external spreadsheet runtime, shell recalculation, package
installation, or separate validator.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
