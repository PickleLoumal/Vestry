# SaaS valuation compression

This workflow compares dated SaaS valuation observations without a private data
connector or preloaded market table.

- Public prices come from `market_quote_history`.
- Financing, ARR, and company facts come from cited `web_search` sources.
- Currency and macro inputs come from their canonical reads when required.
- Use `vql_query` for multiples, decompositions and ranges; render requested charts in `analysis_exec`.

See `SKILL.md` for the execution and evidence contract. Undisclosed ARR or
valuation remains unavailable unless the user explicitly requests a labeled
assumption scenario.
