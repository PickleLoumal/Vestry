---
name: fs-variance-commentary
display_name: Variance commentary
domain: finance
version: "5"
priority: 52
description: "Explain actual-versus-plan or period-over-period financial variances from evidence-backed inputs without inventing operational drivers."
when_to_use: "Use for budget-versus-actual, forecast-versus-actual, management variance commentary, bridge analysis, or controller review notes."
allowed_tools:
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Variance commentary

Define entity, currency, period, comparison basis, materiality, and the requested
line hierarchy. Use canonical reads for Vestry-held household data. For business
GL, headcount, volume/rate, or departmental plan data not represented by Vestry,
require current-turn user evidence; do not claim access to an internal ledger.

Use `vql_query` to group actuals and budgets on comparable periods and categories.
Join scoped relations or bind sourced values to calculate absolute and percentage
variances, separate price/volume/mix where inputs support it, rank material
drivers, and build bridges. Commentary must name the observation that supports
each driver. A variance alone does not identify its operational cause.
