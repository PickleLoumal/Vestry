---
name: fs-tear-sheet
display_name: Company tear sheet
domain: finance
version: "5"
priority: 64
description: "Create an audience-specific company one-pager or tear sheet from cited public sources and canonical market data."
when_to_use: "Use for company profiles, one-pagers, tear sheets, fact sheets, sales briefs, transaction profiles, or corporate-development snapshots."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - web_search
  - vql_query
  - vql_describe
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

Use `vql_query` metrics from source references for growth, margins, capitalization, enterprise value,
multiples, peer summaries, and transaction comparisons. Render requested charts in `analysis_exec`. Reconcile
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
