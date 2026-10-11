---
name: fs-idea-generation
display_name: Investment idea generation
domain: finance
version: "4"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
