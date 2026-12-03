---
name: data-public-company-facts
display_name: Public company facts
domain: markets
version: "5"
priority: 44
description: "Research public-company fundamentals, earnings, dividends, options context, and analyst claims from citable sources."
when_to_use: "Use for public-company facts beyond canonical quote and price history, including fundamentals, earnings, dividends, or analyst expectations."
allowed_tools:
  - market_quote_history
  - web_search
  - vql_query
  - vql_describe
---

# Public company facts

Use `market_quote_history` for all current and historical prices. Use
`web_search` for fundamentals and event data, preferring issuer filings,
investor-relations releases, exchanges, and regulators. A search result or
aggregator snippet is not a substitute for the underlying dated source when a
primary source is available.

Use `vql_query` metrics bound to comparable typed source values. Do not
call a market-data provider from Python; this skill is a research workflow, not
a second connector.
