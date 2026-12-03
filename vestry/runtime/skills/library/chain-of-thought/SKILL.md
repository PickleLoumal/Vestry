---
name: chain-of-thought
display_name: Structured reasoning checklist
domain: reasoning
version: "5"
priority: 30
description: "Check data relevance, calculations and consistency in complex analysis."
when_to_use: Complex multi-step analysis that needs an internal consistency check.
allowed_tools:
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

## Internal consistency review

Select the data relevant to the question and check its freshness, source quality
and missing dependencies. Investigate unexpected results using comparable
observations rather than forcing agreement with a historical benchmark.

Reuse published facts and results. Check financial aggregates and arithmetic
with `vql_query` using the same scope and units. Do not expose private chain-of-thought or provider reasoning.
