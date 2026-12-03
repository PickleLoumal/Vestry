---
name: lb-buffett-moat
display_name: Buffett moat analysis
domain: investing
version: "5"
priority: 46
description: "Evaluate a public company's moat, financial quality, capital allocation, valuation, and long-term visibility from cited sources."
when_to_use: "Use for Buffett-style business quality, moat, management, valuation, or long-horizon stock analysis."
allowed_tools:
  - market_quote_history
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Buffett moat analysis

## Required domain method

Read [domain-method.md](domain-method.md) before applying this framework. It is
mandatory and owns the business-quality, owner-earnings, reconciliation,
scenario, limitation, and evidence methodology. Also read
[references/scoring.md](references/scoring.md) before every analysis; it owns
the mandatory evaluation dimensions even when no synthetic score is requested.
Read [references/output.md](references/output.md) before producing a full report;
it is not required for a narrowly scoped question.

Use `web_search` for current primary filings, investor materials, competitive
evidence, and capital-allocation history. Use `market_quote_history` for price
context only. Separate durable evidence from narrative claims and do not convert
a qualitative moat judgment into a precise score unless the user supplied a
scoring rubric.

Use `vql_query` metrics from source references for margins, returns on capital, reinvestment, balance-sheet
trends, valuation ranges, and sensitivity tables. Do not imitate a living or historical person's voice.
