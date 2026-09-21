---
name: fs-tear-sheet
display_name: Company tear sheet
version: "2"
priority: 64
description: "Create an audience-specific company one-pager or tear sheet from cited public sources and canonical market data."
when_to_use: "Use for company profiles, one-pagers, tear sheets, fact sheets, sales briefs, transaction profiles, or corporate-development snapshots."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Company tear sheet

## Required domain resources

Read `domain-method.md` in full before collecting or calculating tear-sheet
content. Then read exactly one matching audience method in full:
`references/equity-research.md`, `references/ib-ma.md`,
`references/corp-dev.md`, or `references/sales-bd.md`.

Confirm the company, security, as-of date, audience, and whether the user wants
equity-research, investment-banking/M&A, corporate-development, or sales/BD
emphasis. Use `web_search` for filings, issuer materials, ownership, management,
transactions, customers, partners, competitors, and dated consensus claims.
Use `market_quote_history` for price and performance; use `market_fx_rates`
for explicit cross-currency normalization. Never claim access to a private
terminal or subscription database.

Use `analysis_exec` for growth, margins, capitalization, enterprise value,
multiples, peer summaries, transaction comparisons, and charts. Reconcile
periods, currency, units, share counts, and reported-versus-adjusted definitions.
Mark unavailable facts rather than filling them from training knowledge.

Keep the tear sheet compact and audience-specific:

- equity research: thesis changes, operating KPIs, estimates, valuation, risks;
- IB/M&A: business mix, transaction context, capitalization, peers, precedents;
- corporate development: strategic fit, integration, concentration, ownership;
- sales/BD: plain-language business, priorities, relationships, conversation cues.

Every factual field needs a dated source. Synthesized implications must be
labeled as analysis. For a requested file, create a self-contained HTML, CSV,
image, or spreadsheet through `$VESTRY_OUTPUTS_DIR` and `$VESTRY_RESULTS_PATH`; do not
promise a Word/Node workflow the runtime does not own.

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
