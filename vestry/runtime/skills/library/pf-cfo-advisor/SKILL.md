---
name: pf-cfo-advisor
display_name: CFO advisor
version: "2"
priority: 80
description: "Support startup cash, runway, unit-economics, planning, fundraising, and board-finance decisions from verified inputs."
when_to_use: "Use for startup CFO questions, burn and runway, unit economics, forecasts, fundraising scenarios, or board financial packages."
allowed_tools:
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - quant_get_balance
  - ledger_transactions_query
  - web_search
  - analysis_exec
  - analysis_write
---

# CFO advisor

Before applying this Skill, call `Skill` again with
`{"skill":"pf-cfo-advisor","resource":"domain-method.md"}`. The companion
domain method is mandatory for method selection, calculations, validation, and
interpretation.

Use canonical financial reads for facts already represented in Vestry. Ask for
business-only inputs such as customers, cohorts, pricing, headcount plans, cap
table, fundraising terms, and management targets when they are absent. Use
`web_search` only for current external benchmarks or financing facts and cite them.

Use `analysis_exec` for cash forecasts, scenario runway, LTV/CAC, contribution
margin, break-even, dilution, fundraising, and board tables. Do not redefine
canonical household balances or stable product metrics. Separate actuals, plan,
assumptions, and scenario outputs, with a decision-oriented summary and material
risks. No shell scripts or bundled calculators are part of this workflow.

## Analysis contract

Resolve searchable reads by exact name with `tool_search` and invoke them with
`use_tool`. Use only evidence-backed or current-turn user inputs. Pass only needed
`{name, selection, evidence_ref}` inputs (choose `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result) to `analysis_exec`, read the typed value with
`$VESTRY_DATA_DIR`, and publish results with `$VESTRY_RESULTS_PATH` including unit,
currency when applicable, precision, rounding, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue running work
with `analysis_write`. Use `$VESTRY_OUTPUTS_DIR` and `$VESTRY_RESULTS_PATH` for a requested
chart or table file. Do not depend on runtime package installation or run shell commands, query private
storage, or call an external provider from Python.
