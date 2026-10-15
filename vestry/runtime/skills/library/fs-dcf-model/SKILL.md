---
name: fs-dcf-model
display_name: DCF model
domain: finance
version: "5"
priority: 80
description: "Build an evidence-backed discounted-cash-flow valuation and optional spreadsheet artifact from cited company inputs."
when_to_use: "Use for intrinsic value, DCF, enterprise-to-equity bridges, WACC, terminal value, or valuation sensitivity analysis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# DCF model

## Required domain resources

Read `domain-method.md` in full before building, interpreting, or publishing a
DCF. Read `TROUBLESHOOTING.md` whenever source normalization, formula,
reconciliation, terminal-value, spreadsheet, or sensitivity validation fails.

Collect filed revenue, margins, taxes, depreciation, capital expenditure,
working capital, debt, cash, diluted shares, and segment facts with
`web_search`, preferring issuer and regulator sources. Use
`market_quote_history` for dated price context, `market_fx_rates` for explicit
cross-currency normalization, and `market_macro_indicators` only for a dated
macro observation. Separate reported facts, user assumptions, and external
benchmarks.

Use `analysis_exec` to build historical drivers, projections, WACC, terminal
value, present values, the enterprise-to-equity bridge, implied per-share value,
and bear/base/bull sensitivities. Every formula must be reproducible from named
inputs. Reconcile units, currency, fiscal periods, share counts, net debt, and
terminal assumptions before publishing a result.

For a requested spreadsheet, create the `.xlsx` only through
`$VESTRY_OUTPUTS_DIR` using the installed Python spreadsheet libraries, include
sources and assumptions in the workbook, validate formulas and key
reconciliations in the same execution, then expose it with `$VESTRY_RESULTS_PATH`.
There is no Office add-in, shell recalculation step, package installation, or
skill-owned validator.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
