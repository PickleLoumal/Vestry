---
name: inv-dcf-valuation
display_name: DCF valuation
version: "2"
priority: 58
description: "Build an evidence-backed discounted-cash-flow valuation with explicit assumptions, scenarios, sensitivities, and enterprise-to-equity reconciliation."
when_to_use: "Use for intrinsic value, DCF, WACC, terminal value, margin of safety, or bear/base/bull cash-flow valuation of a public company."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# DCF valuation

## Required domain method

Read [domain-method.md](domain-method.md) before constructing or interpreting a
DCF. It is mandatory and owns cash-flow definitions, forecast ordering,
formulas, reconciliation, sensitivities, limitations, and output evidence.

Confirm issuer/security, valuation date, reporting currency, forecast horizon,
cash-flow definition, and whether the user supplied any assumptions. Use
`web_search` for filed revenue, operating cash flow, capital expenditure, taxes,
depreciation, working capital, debt, cash, diluted shares, segments, guidance,
and other primary issuer facts. Use `market_quote_history` for dated market price,
`market_fx_rates` for explicit cross-currency normalization, and
`market_macro_indicators` for a dated risk-free or macro observation. Treat
external benchmarks and user assumptions separately from reported facts.

## Model construction

1. Reconcile historical revenue, margins, taxes, D&A, capex, working capital,
   operating cash flow, free cash flow, stock compensation, net debt, and diluted
   shares across comparable fiscal periods.
2. Choose FCFF or FCFE explicitly. For FCFF, forecast operating drivers, calculate
   after-tax operating profit plus non-cash charges less capex and working-capital
   investment, discount at WACC, then bridge enterprise value to equity value.
3. Build bear, base, and bull cases with explicit revenue/segment growth, margin,
   reinvestment, tax, dilution, discount-rate, and terminal assumptions. Taper
   growth toward a sustainable terminal state; do not extrapolate a peak cycle.
4. Calculate cost of equity, after-tax cost of debt, market-value capital weights,
   WACC, discount factors, present values, terminal value, equity value, per-share
   value, margin of safety, and probability-weighted results in `analysis_exec`.
5. Show a WACC/terminal-growth sensitivity grid and at least one operating-driver
   sensitivity. Use an exit multiple only when a cited, definition-compatible
   mature-peer benchmark exists; otherwise omit it.

For perpetual growth, require `WACC > g` and disclose the terminal-value share of
enterprise value. Check that net debt sign, non-operating assets, minority
interest, pension/lease treatment, share count, currency, units, stub periods,
and discount timing reconcile. Flag negative or unstable cash flow, cyclically
elevated margins, high terminal-value dependence, and material sensitivity to
small assumption changes. A DCF is a range, not a precision claim.

## Output

Return source-period base metrics; historical drivers; assumption ledger with
fact/benchmark/user/model provenance; bear/base/bull projections; WACC build;
discounted cash flows; terminal-value calculation; enterprise-to-equity bridge;
per-share values; probability-weighted range; sensitivity tables; current-price
comparison; failure conditions; and the facts that remain unavailable. Do not
produce a value from incomplete debt, cash, share-count, or currency evidence
without labeling the result as an assumption-only illustration.

For a requested workbook or chart, create it only with `$VESTRY_OUTPUTS_DIR` using
installed Python libraries, include sources and assumptions, validate formulas
and reconciliations in the same execution, and expose it with
`$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads by
exact `tool_search` and `use_tool`. Pass only needed inputs shaped as
`{name, selection, evidence_ref}` to `analysis_exec`, choosing `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read each selection with
`$VESTRY_DATA_DIR` and inspect `anchor` for issuer, period, unit, currency,
and price-date semantics. Publish all derived values with `$VESTRY_RESULTS_PATH`, including
unit, currency where applicable, precision, rounding, scenario, formula identity,
and comparison scope. The runtime binds the complete inherited data manifest and execution receipt
automatically. Continue running work with `analysis_write`. Never install
packages, read private storage, or call an external
provider from Python. Missing critical facts remain unavailable.
