---
name: office-investment-memo
display_name: Investment memo
version: "2"
priority: 56
description: "Draft a professional, evidence-backed VC, PE, public-equity, or credit investment memo with traceable analysis and a balanced decision record."
when_to_use: "Use for a full investment memo, deal summary, quick take, follow-on update, or committee decision document across private and public investments."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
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

Adapt the memo to the investment type while preserving a common decision spine:

- executive decision, ask, and conditions;
- business, product, market, competition, team or management, and moat;
- historical financials, operating KPIs, unit economics or credit quality;
- valuation or transaction terms, capitalization, use of funds, and liquidity;
- operating plan, scenarios, returns, sensitivities, and exit or repayment path;
- thesis pillars, catalysts, disconfirming evidence, risks and mitigants;
- open diligence, decision criteria, recommendation, and next actions.

Use analysis_exec to normalize historicals, reconcile tables, calculate growth,
margins, unit economics, capitalization, dilution, leverage, coverage,
valuation, returns, scenarios, and sensitivities. Require every output to tie to
evidenced facts and explicit assumptions. Missing terms or diligence remain
open; do not fill them with generic benchmarks or suppress the bear case.

Return a balanced memo whose recommendation is explicitly evaluated against
the user's mandate and conditions, not presented as personal investment advice.
If requested, create a new Markdown, HTML, workbook, or chart artifact; never
control an external application or overwrite an existing file.

## Analysis contract

Resolve searchable reads by exact name with tool_search and use_tool. Pass only
required current-turn {name, selection, evidence_ref} inputs to analysis_exec:
value for one canonical quantity or literal, record for its complete evidence
row, or result for the full immutable tool result. In Python read
$VESTRY_DATA_DIR and inspect anchor before using its scope or semantics.
Publish each answerable derived quantity through publish a value in `$VESTRY_RESULTS_PATH` with unit, currency
when applicable, precision, rounding, and scope_relation="comparison" for
genuine cross-observation comparisons. The runtime binds the complete inherited data manifest and execution receipt
automatically so the memo's calculations retain full lineage.

Continue with analysis_write. Set terminate: true on analysis_write only to abandon an execution
that is still running. Create files only through $VESTRY_OUTPUTS_DIR and expose them
with `$VESTRY_RESULTS_PATH`. Never install packages, use external
application, access private storage, or call providers from Python.
