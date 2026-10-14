---
name: chain-of-thought
display_name: Structured reasoning checklist
domain: reasoning
version: "4"
priority: 30
description: "Check data relevance, calculations and consistency in complex analysis."
when_to_use: Complex multi-step analysis that needs an internal consistency check.
allowed_tools:
  - analysis_exec
  - analysis_write
---

## Internal consistency review

Select the data relevant to the question and check its freshness, source quality
and missing dependencies. Investigate unexpected results using comparable
observations rather than forcing agreement with a historical benchmark.

Use canonical producer values and the existing `analysis_exec` tool contract for
new calculations. Quantities and factual claims follow the always-loaded Evidence
authoring contract, including when reusing earlier results. Do not expose private
chain-of-thought or provider reasoning.
