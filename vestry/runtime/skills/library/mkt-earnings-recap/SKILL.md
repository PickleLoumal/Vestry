---
name: mkt-earnings-recap
display_name: Earnings recap
domain: markets
version: "4"
priority: 50
description: "Explain a completed earnings event from the issuer release, filed results, cited expectations, and verified price reaction."
when_to_use: "Use after earnings to compare reported results with guidance or attributed expectations and review the market reaction."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Earnings recap

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-earnings-recap","resource":"domain-method.md"}`. The companion
domain method is mandatory for method selection, calculations, validation, and
interpretation.

Use `web_search` for the issuer earnings release, filed statements, presentation,
and call transcript or prepared remarks when available. Use expectations only when
their source and timestamp are explicit. Use `market_quote_history` for a common
pre/post-event price window.

Use `analysis_exec` for growth, margins, surprise calculations, guidance midpoint
comparisons, and event-window returns. Attribute price movement as an observation;
describe causal explanations only when supported by dated sources. Call out
accounting-scope changes and missing consensus fields.

## Execution boundary

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
