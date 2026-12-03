---
name: fs-unit-economics
display_name: Unit economics
domain: finance
version: "6"
priority: 52
description: "Analyze evidenced customer, cohort, retention, acquisition-cost, revenue-quality, and margin data with reproducible Python calculations."
when_to_use: "Use for ARR bridges, cohort analysis, LTV/CAC, retention, payback, revenue quality, customer concentration, or margin waterfalls."
allowed_tools:
  - market_fx_rates
  - web_search
  - vql_query
  - vql_describe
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

Validate the population and control totals. Use `vql_query` metrics on sourced
cohort totals to build the ARR
bridge; calculate logo and dollar retention, expansion, contraction, churn,
CAC, payback, LTV under an explicit method, LTV/CAC, concentration and segment comparisons. Use `analysis_exec` to
construct cohort matrices from external event files. Reconcile every
derived total to its source frontier. Avoid dividing by an annualized churn
rate without stating the time and survival assumptions. Missing acquisition
spend, gross margin, new-customer count, or cohort history makes the dependent
metric unavailable.

If requested, create a new sourced workbook, CSV, dashboard table, or chart
artifact without controlling an external application or private analytics
platform.
