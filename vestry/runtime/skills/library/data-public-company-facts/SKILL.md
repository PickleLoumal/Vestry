---
name: data-public-company-facts
display_name: Public company facts
domain: markets
version: "4"
priority: 44
description: "Research public-company fundamentals, earnings, dividends, options context, and analyst claims from citable sources."
when_to_use: "Use for public-company facts beyond canonical quote and price history, including fundamentals, earnings, dividends, or analyst expectations."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Public company facts

Use `market_quote_history` for all current and historical prices. Use
`web_search` for fundamentals and event data, preferring issuer filings,
investor-relations releases, exchanges, and regulators. A search result or
aggregator snippet is not a substitute for the underlying dated source when a
primary source is available.

Use `analysis_exec` for any arithmetic across the sourced observations. Do not
call a market-data provider from Python; this skill is a research workflow, not
a second connector.

## Execution boundary

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
