---
name: fs-3-statement-model
display_name: Three-statement model
version: "2"
priority: 80
description: "Build an evidence-backed integrated income statement, balance sheet, and cash-flow model with transparent assumptions."
when_to_use: "Use for integrated financial projections, three-statement models, working-capital schedules, debt schedules, or forecast balance-sheet analysis."
allowed_tools:
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Three-statement model

## Required domain resources

Read `domain-method.md` and `references/formulas.md` in full before building or
changing an integrated model. Also read `references/sec-filings.md` when filings
supply historical data and `references/formatting.md` before producing a
workbook artifact.

Gather audited and interim statements, accounting notes, debt maturities, share
counts, tax disclosures, segment data, and management guidance with
`web_search`, preferring issuer and regulator sources. Record period, unit,
currency, instant-versus-duration semantics, restatements, and reported versus
adjusted definitions. Use `market_fx_rates` only for an explicit cited currency
conversion.

Use `analysis_exec` to normalize historicals, derive operating drivers, build
assumptions, project the income statement, working capital, fixed assets, debt,
taxes, equity, cash flow, and the balance sheet, and run bear/base/bull
sensitivities. The model must enforce: balance sheet balances; cash roll-forward
ties; retained earnings and debt schedules reconcile; depreciation and capital
expenditure link; and signs/units remain consistent.

Separate raw observations, user assumptions, formulas, and outputs. Never infer
a missing reported line from a generic industry default without labeling it as a
user-approved scenario. For a requested workbook, generate one sourced `.xlsx`
through `$VESTRY_OUTPUTS_DIR`, include assumptions, historicals, schedules, three
statements, checks, and scenarios, validate it in the same Python execution, and
expose it with `$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Pass only required
current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`:
choose `value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Read selected JSON
with `$VESTRY_DATA_DIR` and inspect `anchor` for canonical semantics.
Publish derived values with `$VESTRY_RESULTS_PATH`, including unit, currency when
applicable, precision, rounding, and comparison scope. The runtime binds the
complete inherited data manifest and execution receipt explicitly. Continue running work with
`analysis_write`. Create files only through `$VESTRY_OUTPUTS_DIR` and expose them
with `$VESTRY_RESULTS_PATH`. Never install packages, use Office
runtime, access private storage, or call external providers from Python.
