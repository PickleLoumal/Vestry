---
name: mkt-saas-valuation-compression
display_name: SaaS valuation compression
version: "2"
priority: 50
description: "Analyze changes in SaaS valuation multiples across dated financing or market observations using cited inputs."
when_to_use: "Use for ARR-multiple compression or expansion, round-to-round SaaS valuation comparisons, and evidence-based attribution of multiple changes."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# SaaS valuation compression

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-saas-valuation-compression","resource":"domain-method.md"}`.
The companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Define the company, observation dates, valuation basis, and whether the analysis
uses private financing rounds or public market capitalization. Use
`web_search` for primary financing announcements, filings, issuer metrics, and
dated industry evidence. Use `market_quote_history` for public-company price
history, `market_fx_rates` for explicit cross-currency work, and
`market_macro_indicators` only for relevant dated macro observations.

Do not estimate undisclosed ARR or valuation from stage heuristics. If the user
wants an assumption-driven scenario, label the assumption and show a range.
Never use a preloaded multiple table, future-dated market event, social-media
claim, or stale comparator as current evidence.

Use `analysis_exec` to calculate valuation/ARR multiples, round-to-round
changes, ARR and valuation growth, decomposition identities, peer comparisons,
and sensitivities. Reconcile currency, valuation definition, ARR period, diluted
ownership, and transaction date. A requested chart is generated with installed
Python libraries through `$VESTRY_OUTPUTS_DIR` and exposed via `$VESTRY_RESULTS_PATH`.

Return a one-sentence finding, an observation table, the arithmetic
decomposition, evidence for and against each proposed driver, comparable
context, forward conditions, uncertainty, and a source appendix. Correlation
with rates or narrative changes is not causal proof.

## Analysis contract

Resolve searchable reads with exact `tool_search` + `use_tool`. Pass only
needed current-turn `{name, selection, evidence_ref}` inputs (choose `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result) to `analysis_exec`, read
typed values with `$VESTRY_DATA_DIR`, and publish results with
`$VESTRY_RESULTS_PATH` including unit, currency, precision, rounding, and comparison
scope. The runtime binds the complete inherited data manifest and execution receipt explicitly. Continue
running work with `analysis_write`. Do not depend on runtime package installation or use
a private provider, or make network calls from Python.
