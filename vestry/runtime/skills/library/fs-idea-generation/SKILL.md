---
name: fs-idea-generation
display_name: Investment idea generation
version: "2"
priority: 52
description: "Source and rank long, short, thematic, or event-driven public-market research candidates from a cited universe and reproducible screens."
when_to_use: "Use for idea sourcing, candidate screens, thematic sweeps, watchlist prioritization, or a documented research funnel."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Investment idea generation

Define direction, security types, investable geography, sector, market-cap and
liquidity bounds, style or theme, as-of date, holding horizon, exclusions, and
the user's decision criteria. A screen must start from an explicit, evidenced
candidate universe. web_search can discover and substantiate candidates but is
not a complete exchange database; never describe search results as an
exhaustive market screen.

Use issuer, regulator, exchange, index-provider, and other clearly identified
sources for company facts. Use market_quote_history for one aligned price
window per shortlisted security, market_fx_rates for explicit currency
normalization, and market_macro_indicators only when the screen requires
dated macro context. Do not infer current valuation, ownership, short interest,
or analyst coverage from an undated snippet.

Use analysis_exec to normalize the evidenced universe, calculate stated
screen factors, apply inclusion/exclusion rules, rank candidates, compare
peers, test sensitivities, and produce a reproducible funnel from universe to
shortlist. Missing factors remain missing rather than silently failing or
passing. Separate measured screen results from the model's qualitative thesis.

Return the universe and methodology, attrition by rule, shortlist comparison,
one-line hypothesis, catalysts, disconfirming evidence, risks, crowding/data
gaps, and the next diligence step for each candidate. A candidate is a research
lead, not an investment recommendation.

## Analysis contract

Resolve searchable tools by exact name using tool_search and use_tool.
Pass only required current-turn {name, selection, evidence_ref} inputs to
analysis_exec: value for one canonical quantity or literal, record for
its complete evidence row, or result for the full immutable tool result. Read
$VESTRY_DATA_DIR and inspect anchor before calculating. Publish
derived factors, ranks, returns, and comparisons through publish a value in `$VESTRY_RESULTS_PATH` with unit,
currency when applicable, precision, rounding, and
scope_relation="comparison" for genuine cross-observation comparisons. The
runtime binds the complete inherited data manifest and execution receipt explicitly.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create requested artifacts only through $VESTRY_OUTPUTS_DIR and expose them with
`$VESTRY_RESULTS_PATH`. Do not depend on runtime package installation or access a private
screener or storage system, or call providers from Python.
