---
name: inv-competitor-analysis
display_name: Competitor analysis
version: "2"
priority: 58
description: "Assess competitive position, moat durability, industry structure, pricing power, and peer economics from cited public evidence."
when_to_use: "Use for competitor mapping, moat analysis, peer benchmarking, market-share dynamics, Porter's Five Forces, or competitive investment risks."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Competitor analysis

## Required domain method

Read [domain-method.md](domain-method.md) before performing this analysis. It is
mandatory and owns the peer-boundary, moat, industry-structure, calculation,
reconciliation, scenario, and evidence-output methodology.

Confirm the target, product/segment, geography, time horizon, peer set, reporting
currency, and decision question. If the peer boundary materially changes the
answer, ask the user or state a defensible proposed set before calculating. Use
`web_search` for regulator filings, issuer materials, customer/industry evidence,
patents, regulation, and dated market-share observations, preferring primary
sources. Use `market_quote_history` for aligned public-security returns and price
context, `market_fx_rates` for explicit currency normalization, and
`market_macro_indicators` only for a named current industry exposure. Never
claim access to subscription research, private company metrics, or private
consensus.

## Analysis framework

1. **Industry definition** — define customer job, product boundary, geography,
   value chain, substitutes, market size, growth, and the 3–5 operating metrics
   that actually govern competition.
2. **Peer comparability** — reconcile fiscal calendars, currency, units, business
   mix, GAAP/adjusted definitions, market-cap date, and missing observations.
3. **Moat evidence** — test network effects, cost advantage, intangible assets,
   switching costs, and efficient scale. Rate width, durability, and widening,
   stable, or narrowing trend from observable evidence rather than brand fame.
4. **Five Forces** — assess rivalry, entry barriers, supplier power, buyer power,
   and substitutes. Show evidence and uncertainty for each score.
5. **Peer economics** — compare growth, gross/operating/FCF margins, ROIC, capital
   intensity, R&D productivity, leverage, retention or concentration where
   disclosed, valuation, and market-share direction.
6. **Strategic position** — evaluate product differentiation, pricing power,
   distribution, ecosystem, innovation cadence, regulation, management response,
   M&A, partnerships, and disruption or adjacency risk.
7. **Synthesis** — identify durable advantages, structural vulnerabilities,
   leading indicators, disconfirming evidence, and how competitive quality should
   affect growth, margin, reinvestment, and valuation assumptions.

Use `analysis_exec` for normalization, growth/margin/ROIC comparisons, HHI where
complete shares exist, weighted scorecards, share trends, relative returns, and
scenario sensitivities. Never calculate an industry average from an incomplete
or selectively observed peer set without labeling the coverage.

## Output

Return an executive moat/position assessment; industry and peer definitions;
evidence-backed Five Forces; target and peer KPI table; market-share and pricing-
power analysis; innovation and management assessment; moat score with component
rationale; bull/base/bear competitive paths; valuation implications; catalysts,
risks, monitoring KPIs, and an evidence appendix. Missing private-company,
customer, market-share, or consensus observations must be shown as unavailable,
not estimated silently.

For a requested chart or table file, create it only with `$VESTRY_OUTPUTS_DIR` inside
the analysis workspace, validate it against emitted values, and expose it with
`$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads by
exact `tool_search` and `use_tool`. Pass only required inputs shaped as
`{name, selection, evidence_ref}` to `analysis_exec`, choosing `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor` for issuer, period, unit, currency,
and scope semantics. Publish every derived result with `$VESTRY_RESULTS_PATH`, including
unit, currency when applicable, precision, rounding, peer/scenario scope, and
`scope_relation="comparison"` for cross-company work. The runtime binds the
complete inherited data manifest and execution receipt explicitly. Continue running work with
`analysis_write`. Do not depend on runtime package installation or read private
storage, or call an external provider from Python.
