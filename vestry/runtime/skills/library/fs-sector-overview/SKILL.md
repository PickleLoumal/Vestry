---
name: fs-sector-overview
display_name: Sector overview
domain: finance
version: "6"
priority: 52
description: "Create a dated, cited sector landscape with explicit universe, market structure, company comparisons, valuation context, and investment debates."
when_to_use: "Use for sector or subsector research, industry landscapes, thematic reports, competitive maps, or a public-company universe comparison."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Sector overview

Define the sector and exclusions, geography, value-chain boundaries, public or
private-company scope, as-of date, audience, decision use, required depth, and
comparison universe. An overview is only as complete as its evidenced universe;
do not call search results comprehensive or convert overlapping TAM claims into
one authoritative market size.

Use web_search for dated regulator, statistical-agency, industry-body, company,
filing, transaction, and methodology sources. Prefer primary sources and state
how market-size definitions differ. Use market_quote_history for aligned
public-security histories, market_fx_rates for explicit currency normalization,
and market_macro_indicators for relevant dated macro series. Do not infer
market share, private-company financials, consensus, or transaction multiples
from unsupported snippets.

Align currencies and fiscal periods before using `vql_query` to calculate stated
growth rates, concentration, margins, valuation measures, historical ranges,
and relative performance. Generate requested chart artifacts in `analysis_exec`. Build comparisons only across
compatible definitions. Keep company-reported, third-party-estimated,
user-assumed, and derived values distinct. When a denominator or universe is
unknown, market share and aggregate totals are unavailable.

If
requested, create a new report, workbook, CSV, or chart artifact from the same
evidence; do not control an external application.
