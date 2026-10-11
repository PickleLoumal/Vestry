---
name: pf-cfo-advisor
display_name: CFO advisor
domain: personal_finance
version: "3"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
