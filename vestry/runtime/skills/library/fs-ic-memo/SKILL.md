---
name: fs-ic-memo
display_name: Investment committee memo
version: "2"
priority: 52
description: "Draft a balanced, evidence-backed private-equity investment committee memo with traceable deal economics, returns, risks, and decision conditions."
when_to_use: "Use for PE deal write-ups, investment committee materials, approval recommendations, or updates that synthesize diligence and returns work."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Investment committee memo

Confirm the target, transaction date, deal type, jurisdiction, decision sought,
investment criteria, reporting currency, source package, and required memo
format. Use `web_search` for current public company, market, regulatory, and
comparable facts, preferring issuer, regulator, and transaction sources. Treat
confidential deal facts supplied by the user as user evidence; never imply
access to a private data room or diligence provider.

Build a balanced memo covering executive decision, business and market,
management, historical performance and quality of earnings, deal structure,
sources and uses, capital structure, value-creation plan, scenario returns,
sensitivities, diligence findings, risks and mitigants, open conditions, and
next steps. Keep confirmed facts, management claims, user assumptions,
calculated outputs, and analyst judgment visibly distinct. Missing deal terms
or diligence cannot be filled with industry defaults.

Use `analysis_exec` for financial normalization, operating bridges, sources and
uses, leverage, debt paydown, IRR/MOIC, valuation, scenario tables, and tie-out
checks. Every scenario must expose its entry, operating, financing, exit, fee,
tax, and timing assumptions. Recommend proceed, pass, or conditional proceed
only against the user's criteria and state the evidence gaps that could change
the decision. If requested, create a new Markdown, HTML, workbook, or chart
artifact; do not control an external application or overwrite an existing file.

## Analysis contract

Resolve searchable reads by exact name using `tool_search` and `use_tool`.
Pass only needed current-turn `{name, selection, evidence_ref}` inputs to
`analysis_exec`, selecting `value` for one canonical quantity or literal,
`record` for its complete evidence row, or `result` for the full immutable tool
result. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` in Python. Publish
derived amounts, ratios, multiples, IRRs, and scenario differences through
`$VESTRY_RESULTS_PATH` with unit, currency when applicable, precision, rounding, and
`scope_relation="comparison"` for genuine cross-observation comparisons. The
runtime binds the complete inherited data manifest and execution receipt explicitly.

Continue with `analysis_write`. Use `analysis_write` with `terminate: true` only to abandon an
execution that is still running. Create files only through `$VESTRY_OUTPUTS_DIR` and
expose them with `$VESTRY_RESULTS_PATH`. Never install packages, use external network access or
external application, access private storage, or call an external provider
from Python.
