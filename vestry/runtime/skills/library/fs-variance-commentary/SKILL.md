---
name: fs-variance-commentary
display_name: Variance commentary
version: "2"
priority: 52
description: "Explain actual-versus-plan or period-over-period financial variances from evidence-backed inputs without inventing operational drivers."
when_to_use: "Use for budget-versus-actual, forecast-versus-actual, management variance commentary, bridge analysis, or controller review notes."
allowed_tools:
  - budget_get_plan
  - budget_analyze_execution
  - budget_history_read
  - quant_get_income
  - quant_get_expenses
  - ledger_transactions_query
  - analysis_exec
  - analysis_write
---

# Variance commentary

Define entity, currency, period, comparison basis, materiality, and the requested
line hierarchy. Use canonical reads for Vestry-held household data. For business
GL, headcount, volume/rate, or departmental plan data not represented by Vestry,
require current-turn user evidence; do not claim access to an internal ledger.

Use `analysis_exec` to reconcile scopes, calculate absolute and percentage
variances, separate price/volume/mix where inputs support it, rank material
drivers, and build bridges. Commentary must name the observation that supports
each driver. If the data shows only a variance but not its cause, say
"driver unclear — controller review required" rather than infer one.

Return the headline, material favorable/unfavorable items, evidenced drivers,
timing-versus-structural assessment, open questions, and an audit table linking
each sentence to its source observations.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads with
exact `tool_search` + `use_tool`. Pass required
`{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value`
for one canonical quantity or literal, `record` for its complete evidence row,
or `result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor` for canonical semantics. Publish
derived results with `$VESTRY_RESULTS_PATH`, including unit, currency when applicable,
precision, rounding, and comparison scope. The runtime binds the complete
complete inherited data manifest and execution receipt explicitly. Continue running work with `analysis_write`. Files use
`$VESTRY_OUTPUTS_DIR` and `$VESTRY_RESULTS_PATH`. Never install packages, use external network access,
access private storage, or call external providers from Python.
