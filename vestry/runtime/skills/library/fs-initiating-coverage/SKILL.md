---
name: fs-initiating-coverage
display_name: Initiating coverage
version: "3"
priority: 52
description: "Develop a sourced equity-research initiation from company research, an integrated forecast, valuation, risks, and decision-relevant charts."
when_to_use: "Use for initiating coverage, a first full equity-research report, investment thesis development, financial forecasts, valuation, or coverage-launch materials."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Initiating coverage

## Required domain resources

Read `domain-method.md` in full before starting. For a complete initiation, also
read `references/task1-company-research.md`,
`references/task2-financial-modeling.md`, `references/task3-valuation.md`,
`references/valuation-methodologies.md`, `references/task4-chart-generation.md`,
and `references/task5-report-assembly.md` before their respective dependent
stage. Read `assets/quality-checklist.md` before final publication and
`assets/report-template.md` before producing a report artifact.

Confirm the company/security, audience, as-of date, forecast horizon, reporting
currency, and requested deliverable. The workflow can run end to end in one
analysis when inputs are available; ask only for a material user choice that
would change the result.

1. Research the business, segments, industry, strategy, management claims,
   ownership, catalysts, and risks from primary filings and issuer sources via
   `web_search`.
2. Obtain aligned price history with `market_quote_history`; use
   `market_fx_rates` or `market_macro_indicators` only for an explicit dated
   input.
3. Use `analysis_exec` to normalize historical statements, project operating
   drivers and integrated financials, and reconcile cash, debt, equity, and
   diluted shares.
4. Build DCF and comparable-company valuation with transparent assumptions,
   peer selection, sensitivities, and an enterprise-to-equity bridge.
5. Generate only decision-relevant charts from the same evidence-backed model.
6. Assemble the thesis, variant view, forecasts, valuation range, catalysts,
   risks, monitoring KPIs, and evidence appendix.

Do not fabricate consensus, private data, management biographies, peer metrics,
or a price target. Separate reported facts, cited external expectations, user
assumptions, and calculated outputs. State material evidence gaps and widen
ranges when the thesis depends on them.

For requested deliverables, create supported HTML, CSV, PNG, or `.xlsx`
artifacts through `$VESTRY_OUTPUTS_DIR`; expose each with `$VESTRY_RESULTS_PATH`. The
inline answer remains a complete executive view. Do not require a fixed
multi-request sequence, 25-chart quota, private provider, shell install, or
external document runtime.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Pass only required
current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`:
choose `value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Read selected JSON
with `$VESTRY_DATA_DIR` and inspect `anchor` for canonical semantics.
Publish derived values with `$VESTRY_RESULTS_PATH`, including unit, currency when
applicable, precision, rounding, and comparison scope. The runtime binds the
complete inherited data manifest and execution receipt explicitly. Continue running work with
`analysis_write`. Create files only through `$VESTRY_OUTPUTS_DIR` and expose them
with `$VESTRY_RESULTS_PATH`. Never install packages, use Office
runtime, access private storage, or call external providers from Python.
