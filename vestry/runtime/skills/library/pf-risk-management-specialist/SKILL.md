---
name: pf-risk-management-specialist
display_name: Risk management specialist
domain: personal_finance
version: "3"
priority: 72
description: "Structure ISO 14971 medical-device risk analysis from user-provided lifecycle evidence."
when_to_use: "Use for ISO 14971, medical-device hazard analysis, FMEA, risk controls, residual risk, benefit-risk, or post-market review."
allowed_tools:
  - web_search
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

Use `analysis_exec` for traceability tables, risk matrices, FMEA RPN arithmetic,
control coverage, and residual-risk summaries. Preserve the user's probability and
severity scales rather than silently imposing defaults. Emit calculated values and
register requested artifacts; leave every unsupported cell explicitly unavailable.

## Execution boundary

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
