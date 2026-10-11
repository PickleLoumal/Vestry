---
name: fs-sector-overview
display_name: Sector overview
domain: finance
version: "4"
priority: 52
description: "Create a dated, cited sector landscape with explicit universe, market structure, company comparisons, valuation context, and investment debates."
when_to_use: "Use for sector or subsector research, industry landscapes, thematic reports, competitive maps, or a public-company universe comparison."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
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

Use analysis_exec to normalize currencies and fiscal periods, calculate stated
growth rates, concentration, margins, valuation measures, historical ranges,
relative performance, and chart series, and build comparisons only across
compatible definitions. Keep company-reported, third-party-estimated,
user-assumed, and derived values distinct. When a denominator or universe is
unknown, market share and aggregate totals are unavailable.

Return scope and methodology, market structure and size evidence, value chain,
drivers and risks, competitive landscape, comparable-company table, valuation
context, bull/bear debates, catalysts, implications, and data gaps. If
requested, create a new report, workbook, CSV, or chart artifact from the same
evidence; do not control an external application.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
