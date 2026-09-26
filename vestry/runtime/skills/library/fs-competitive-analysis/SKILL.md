---
name: fs-competitive-analysis
display_name: Competitive analysis
version: "2"
priority: 52
description: "Build a sourced competitive landscape, peer benchmark, strategic synthesis, and optional presentation artifact."
when_to_use: "Use for competitive landscapes, peer comparisons, market positioning, strategic reviews, industry maps, or an investment-oriented competitor deck."
allowed_tools:
  - ask_user_question
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Competitive analysis

## Required domain resources

Read `domain-method.md` in full before defining the market or peer set. Read
`references/frameworks.md` before selecting a positioning framework and
`references/schemas.md` before producing a transaction, scenario, or slide-table
artifact.

Confirm the target or universe, product and geography, audience, depth, peer set,
decision question, reporting currency, as-of date, and requested deliverable. Ask
one grouped round of material questions when these choices would change the
analysis. Preserve user-specified titles, competitors, periods, chart/table
choices, values, and branding requirements exactly.

Use `web_search` for regulator filings, issuer materials, market structure,
transactions, regulation, and other cited public evidence, preferring primary
sources. Use `market_quote_history` for aligned public-security price/return
context, `market_fx_rates` for explicit currency normalization, and
`market_macro_indicators` only for a named current exposure. Never claim private
research, private-company metrics, or subscription data.

## Workflow

1. **Scope and outline** — define 3–5 industry-defining KPIs, propose the peer
   boundary and grouping lens, and agree the narrative/slide outline before
   creating a large artifact.
2. **Market context** — size and growth, value chain or ecosystem, structural
   drivers/headwinds, regulation, and industry economics.
3. **Target and peers** — business model, segments, revenue/growth, margins,
   profitability, capital intensity, customer or supplier concentration,
   retention, market share, and valuation where publicly disclosed.
4. **Positioning** — choose a 2x2, tier, value-chain, ecosystem, or multi-factor
   view whose axes are evidenced and decision-relevant. Read
   `references/frameworks.md` when axis selection needs deeper guidance.
5. **Competitive quality** — assess network effects, switching costs, scale
   economies, intangible assets, pricing power, distribution, innovation,
   management response, vulnerabilities, and current trajectory.
6. **Strategic synthesis** — quantify advantages and signposts, map M&A and
   partnership activity, and provide bull/base/bear paths only when the user
   needs investment scenarios. Read `references/schemas.md` for transaction,
   scenario, and slide-table structures.

Use `analysis_exec` for fiscal/calendar normalization, currency conversion,
growth and margin bridges, peer statistics, HHI, weighted scorecards, transaction
multiples, returns, scenario ranges, and chart-ready tables. Compare only
definition-compatible metrics and identify estimates explicitly. Missing data is
`N/A` with its evidence gap; it is never silently imputed.

## Deliverable quality

The narrative must lead with conclusions, not generic section labels. Every
number carries source, period, unit, and currency. Show actual values alongside
ratings. Keep a metric identical wherever it repeats. For an optional `.pptx`,
`.xlsx`, or chart artifact, use only installed Python libraries inside the
analysis workspace via `$VESTRY_OUTPUTS_DIR`; validate formulas, source tables,
clipping, overlap, contrast, and chart/data equality in the same execution, then
expose it with `$VESTRY_RESULTS_PATH`. The workflow never depends on an external
document runtime or writes directly into a user's open desktop application.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads by
exact `tool_search` and `use_tool`. Pass only required inputs shaped as
`{name, selection, evidence_ref}` to `analysis_exec`, choosing `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read each selection with
`$VESTRY_DATA_DIR` and inspect `anchor` for entity, period, unit, currency,
and scope semantics. Publish derived quantities with `$VESTRY_RESULTS_PATH`, including
unit, currency when applicable, precision, rounding, peer/scenario scope, and
`scope_relation="comparison"` for cross-company work. The runtime binds the
complete inherited data manifest and execution receipt explicitly. Continue running work with
`analysis_write`. Do not depend on runtime package installation or read private
storage, or call an external provider from Python.
