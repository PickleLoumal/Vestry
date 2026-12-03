---
name: fs-ic-memo
display_name: Investment committee memo
domain: finance
version: "6"
priority: 52
description: "Draft a balanced, evidence-backed private-equity investment committee memo with traceable deal economics, returns, risks, and decision conditions."
when_to_use: "Use for PE deal write-ups, investment committee materials, approval recommendations, or updates that synthesize diligence and returns work."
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

# Investment committee memo

Confirm the target, transaction date, deal type, jurisdiction, decision sought,
investment criteria, reporting currency, source package, and required memo
format. Use `web_search` for current public company, market, regulatory, and
comparable facts, preferring issuer, regulator, and transaction sources. Treat
confidential deal facts supplied by the user as user evidence; never imply
access to a private data room or diligence provider.

Keep confirmed facts, management claims, user assumptions,
calculated outputs, and analyst judgment visibly distinct. Missing deal terms
or diligence cannot be filled with industry defaults.

Use `vql_query` for sourced operating bridges, sources and uses, leverage, MOIC and tie-outs.
Use `analysis_exec` for debt waterfalls and irregular-date IRR. Every scenario must expose its entry, operating, financing, exit, fee,
tax, and timing assumptions. Recommend proceed, pass, or conditional proceed
only against the user's criteria and state the evidence gaps that could change
the decision. If requested, create a new Markdown, HTML, workbook, or chart
artifact; do not control an external application or overwrite an existing file.
