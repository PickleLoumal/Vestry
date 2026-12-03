---
name: office-investment-memo
display_name: Investment memo
domain: finance
version: "8"
priority: 56
description: "Draft a professional, evidence-backed VC, PE, public-equity, or credit investment memo with traceable analysis and a balanced decision record."
when_to_use: "Use for a full investment memo, deal summary, quick take, follow-on update, or committee decision document across private and public investments."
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

# Investment memo

## Required domain resource

Read `domain-method.md` in full before structuring the evidence, model, risk
analysis, mandate evaluation, or investment-committee decision record.

Confirm investment type, company or security identity, decision date, mandate
and criteria, amount and instrument, ownership or exposure, jurisdiction,
reporting currency, information cutoff, source package, audience, and requested
memo depth. Treat confidential deal information, fund criteria, management
claims, and user diligence as user evidence. Never imply access to proprietary
deal data, an external document, a data room, or a private research provider.

Use web_search for current public company, market, regulatory, competitive, and
transaction facts, preferring issuer, regulator, exchange, and original deal
sources. Use market_quote_history, market_fx_rates, and
market_macro_indicators only for their canonical dated observations. Cite the
source and date for every external premise and distinguish facts from synthesis.

Align historical definitions. Use `vql_query` metrics on sourced observations to calculate growth,
margins, unit economics, capitalization, dilution, leverage, coverage,
valuation, returns, scenarios, and sensitivities. Require every output to tie to
evidenced facts and explicit assumptions. Missing terms or diligence remain
open; do not fill them with generic benchmarks or suppress the bear case.

If requested, create a new Markdown, HTML, workbook, or chart artifact; never
control an external application or overwrite an existing file.
