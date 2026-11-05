---
name: fs-financial-plan
display_name: Financial plan
domain: finance
version: "6"
priority: 80
description: "Build an evidence-backed household financial plan from canonical ledger, budget, goal, and market reads with transparent Python projections."
when_to_use: "Use for comprehensive planning, retirement or education funding, cash-flow projections, goal trade-offs, insurance gaps, and plan reviews."
allowed_tools:
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Financial plan

Establish one household scope: actor and ledger, as-of date, timezone,
reporting currency, planning horizon, included people and accounts, tax
jurisdiction, goals, and transaction exclusions. Use canonical Ledger, Quant,
Budget, and Goal reads for recorded facts. Load missing searchable tools by exact
name with `tool_search`, then call their native schemas directly. Establish which
household assets and obligations the ledger covers. Keep missing accounts, benefit
estimates, policies, tax rules and estate documents explicitly unavailable.

Use `web_search` for current laws, tax limits, benefit rules, and public market
assumptions when required, preferring official sources and recording their
effective dates. Treat user-supplied ages, future income, spending changes,
returns, inflation, longevity, benefits, education costs, insurance coverage,
and estate facts as explicit assumptions or user evidence.

Use `analysis_exec` to construct annual cash flows, accumulation and
distribution schedules, goal-funding paths, debt and benefit schedules,
deterministic sensitivities, and—only with fully stated distributions and
methodology—probabilistic simulations. Reconcile starting balances and the
first projected period to canonical reads. Keep nominal versus real, pre-tax
versus after-tax, and current versus future currency values distinct. State the
assumptions and calculation basis for probabilities of success, sustainable
spending estimates and recommendations.

If requested, generate a sourced Markdown, HTML, table, or chart
artifact in the analysis workspace.
