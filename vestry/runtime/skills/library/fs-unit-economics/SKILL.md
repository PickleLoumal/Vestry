---
name: fs-unit-economics
display_name: Unit economics
version: "2"
priority: 52
description: "Analyze evidenced customer, cohort, retention, acquisition-cost, revenue-quality, and margin data with reproducible Python calculations."
when_to_use: "Use for ARR bridges, cohort analysis, LTV/CAC, retention, payback, revenue quality, customer concentration, or margin waterfalls."
allowed_tools:
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Unit economics

Confirm the business model, customer and contract grain, cohort definition,
reporting periods, currency, revenue-recognition basis, ARR definition, active
customer rule, churn and expansion definitions, acquisition-cost policy, and
requested segments. Require complete underlying customer or cohort data for
the requested frontier; aggregate management KPIs cannot support a reconstructed
customer-level cohort analysis.

Use web_search for cited issuer filings, reported KPIs, and current benchmark
methodologies when needed, preferring issuer and primary sources. Use
market_fx_rates only for explicit currency conversion. Never mix contracted
ARR with recognized revenue, logos with customer entities, gross with net
retention, or subscription with services revenue. Benchmarks are dated external
comparisons, not universal pass/fail rules.

Use analysis_exec to validate population and control totals; build the ARR
bridge; calculate logo and dollar retention, expansion, contraction, churn,
CAC, payback, LTV under an explicit method, LTV/CAC, concentration, cohort
matrices, margin waterfalls, and segment comparisons; and reconcile every
derived total to its source frontier. Avoid dividing by an annualized churn
rate without stating the time and survival assumptions. Missing acquisition
spend, gross margin, new-customer count, or cohort history makes the dependent
metric unavailable.

Return definitions and data quality, reconciled core metrics, ARR and customer
bridges, absolute and indexed cohorts, segment results, concentration, margin
waterfall, dated benchmarks, sensitivities, red flags, and diligence requests.
If requested, create a new sourced workbook, CSV, dashboard table, or chart
artifact without controlling an external application or private analytics
platform.

## Analysis contract

Pass only required current-turn {name, selection, evidence_ref} inputs to
analysis_exec, choosing value for one canonical quantity or literal, record for
its complete evidence row, or result for the full immutable tool result. In
Python read $VESTRY_DATA_DIR and inspect anchor for definition, unit,
period, and scope. Publish each answerable bridge, rate, ratio, concentration,
cohort, and margin result with publish a value in `$VESTRY_RESULTS_PATH`, including unit, currency where
applicable, precision, rounding, and scope_relation="comparison" for genuine
cross-observation comparisons. The runtime binds the complete inherited data manifest and execution receipt
and lineage automatically.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create files only through $VESTRY_OUTPUTS_DIR and expose them
with `$VESTRY_RESULTS_PATH`. Never install packages, use external
application, access private storage, or call an external provider from Python.
