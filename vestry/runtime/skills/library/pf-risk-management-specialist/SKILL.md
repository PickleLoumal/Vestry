---
name: pf-risk-management-specialist
display_name: Risk management specialist
domain: personal_finance
version: "6"
priority: 72
description: "Structure ISO 14971 medical-device risk analysis from user-provided lifecycle evidence."
when_to_use: "Use for ISO 14971, medical-device hazard analysis, FMEA, risk controls, residual risk, benefit-risk, or post-market review."
allowed_tools:
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Medical-device risk management

Before applying this Skill, call `Skill` again with
`{"skill":"pf-risk-management-specialist","resource":"domain-method.md"}`.
The companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Treat the user's device context, hazards, harms, controls, verification evidence,
and acceptability policy as required inputs. Use `web_search` for current official
standards or regulator guidance; do not invent access to licensed standards text,
clinical evidence, or a quality-management system. This skill does not replace
qualified regulatory, clinical, or safety review.

Use `vql_query` metrics on the stated scoring inputs for FMEA RPN arithmetic.
Use `analysis_exec` for requested traceability tables, risk matrices,
control coverage, and residual-risk summaries. Preserve the user's probability and
severity scales rather than silently imposing defaults. Emit calculated values and
register requested artifacts; leave every unsupported cell explicitly unavailable.
