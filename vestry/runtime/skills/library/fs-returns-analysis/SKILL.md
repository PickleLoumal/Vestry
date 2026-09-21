---
name: fs-returns-analysis
display_name: Returns analysis
version: "2"
priority: 52
description: "Calculate evidence-backed PE deal returns, cash-flow waterfalls, scenarios, sensitivities, and value-creation attribution in Python."
when_to_use: "Use for IRR or MOIC analysis, entry and exit sensitivities, leverage and hold-period cases, returns exhibits, or deal stress tests."
allowed_tools:
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Returns analysis

## Required domain resource

Read `domain-method.md` in full before building sources and uses, debt or
operating schedules, dated cash flows, returns, attribution, scenarios, or
sensitivities.

Establish the transaction as-of date, reporting currency, ownership and
security structure, entry valuation, net debt, fees, financing terms, operating
case, interim cash flows, exit assumptions, taxes, carry, and timing convention.
Every input must come from current-turn user or tool evidence. Enterprise value,
equity contribution, debt paydown, management rollover, and interim
distributions must reconcile before calculating returns.

Use web_search only for cited public deal, company, comparable, regulatory, or
market context. Use market_fx_rates for explicit currency conversion and
market_macro_indicators only for a dated scenario premise. Do not substitute a
generic financing, fee, tax, or exit assumption for a missing deal term.

Use analysis_exec to build the exact dated equity cash-flow schedule; calculate
gross and, when fees/carry/taxes are evidenced, net MOIC and IRR; reconcile
entry and exit equity; construct operating and debt schedules; generate
bull/base/bear cases; and run requested two-way sensitivities. Use a cash-flow
IRR method when interim flows exist, and state the date convention. Attribute
returns only through a reconciled waterfall whose components tie to total
equity value creation; avoid heuristic attribution that double-counts growth,
multiple change, or debt paydown.

Return input and tie-out checks, base-case waterfall, dated cash flows, gross
and net results, scenarios, sensitivities, key drivers, downside cases, and
missing terms. If requested, create a new sourced workbook, CSV, or chart
artifact without overwriting a supplied model.

## Analysis contract

Pass only required current-turn {name, selection, evidence_ref} inputs to
analysis_exec. Use value for one canonical quantity or literal, record for its
complete evidence row, or result for the full immutable tool result. In Python
read $VESTRY_DATA_DIR and inspect anchor for currency, date, unit, and
scope. Publish every answerable derived cash flow, multiple, MOIC, IRR, and
sensitivity value through publish a value in `$VESTRY_RESULTS_PATH` with unit, currency when applicable,
precision, rounding, and scope_relation="comparison" for genuine
cross-observation comparisons. The runtime binds the complete workspace source
lineage automatically.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create files only through $VESTRY_OUTPUTS_DIR and expose them
with `$VESTRY_RESULTS_PATH`. Never install packages, use external
application, access private storage, or call an external provider from Python.
