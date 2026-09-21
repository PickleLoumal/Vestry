---
name: mkt-earnings-recap
display_name: Earnings recap
version: "2"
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

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
market reads with exact `tool_search` + `use_tool`. Pass only needed current-turn
`{name, selection, evidence_ref}` inputs to `analysis_exec`; choose `value` for
one canonical quantity or literal, `record` for one complete evidence row, or
`result` for the full immutable tool result. In Python, read the selected JSON
from `$VESTRY_DATA_DIR` and inspect `$VESTRY_DATA_DIR` for its
canonical semantics. Publish every answerable result with `$VESTRY_RESULTS_PATH`, including
unit, currency when applicable, precision, rounding, and comparison scope. The runtime binds the
the complete inherited data manifest and execution receipt.
Continue running work with `analysis_write`; make missing data explicit.
