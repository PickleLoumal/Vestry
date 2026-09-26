---
name: lb-buffett-moat
display_name: Buffett moat analysis
version: "2"
priority: 46
description: "Evaluate a public company's moat, financial quality, capital allocation, valuation, and long-term visibility from cited sources."
when_to_use: "Use for Buffett-style business quality, moat, management, valuation, or long-horizon stock analysis."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Buffett moat analysis

## Required domain method

Read [domain-method.md](domain-method.md) before applying this framework. It is
mandatory and owns the business-quality, owner-earnings, reconciliation,
scenario, limitation, and evidence methodology. Also read
[references/scoring.md](references/scoring.md) before every analysis; it owns
the mandatory evaluation dimensions even when no synthetic score is requested.
Read [references/output.md](references/output.md) before producing a full report;
it is not required for a narrowly scoped question.

Use `web_search` for current primary filings, investor materials, competitive
evidence, and capital-allocation history. Use `market_quote_history` for price
context only. Separate durable evidence from narrative claims and do not convert
a qualitative moat judgment into a precise score unless the user supplied a
scoring rubric.

Use `analysis_exec` for margins, returns on capital, reinvestment, balance-sheet
trends, valuation ranges, and sensitivity tables. Present evidence by dimension,
counter-evidence, material unknowns, valuation assumptions, and a conditional
conclusion. Do not imitate a living or historical person's voice.

## Execution boundary

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
reads by exact name with `tool_search`, invoke them through `use_tool`, and pass
only needed current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result. Load inputs with
`$VESTRY_DATA_DIR`; publish results with `$VESTRY_RESULTS_PATH` including unit,
currency when applicable, precision, rounding, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt. Continue running work with
`analysis_write`. If a required fact is unavailable, narrow the conclusion.
