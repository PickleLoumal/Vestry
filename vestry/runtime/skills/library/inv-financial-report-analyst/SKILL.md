---
name: inv-financial-report-analyst
display_name: Financial report analyst
version: "2"
priority: 58
description: "Extract cited financial, accounting, risk, governance, and investment insights from company filings and issuer reports."
when_to_use: "Use to analyze or compare a 10-K, 10-Q, 8-K, proxy, annual report, earnings release, investor presentation, or a specific filing section."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Financial report analyst

## Required domain method

Read [domain-method.md](domain-method.md) before analyzing any filing. It is
mandatory and owns filing orientation, statement and footnote analysis,
formulas, cross-statement reconciliation, limitations, and evidence output.

Confirm issuer, form or document type, reporting period, filing/publication date,
currency, requested sections, and whether a prior-period comparison is required.
Analyze user-provided text as user evidence. Otherwise use `web_search` to find
the exact regulator filing or issuer document, preferring primary sources and
recording accession or stable URL, period, and retrieval date. Use
`market_quote_history` only for explicitly requested dated market context and
`market_fx_rates` only for an intentional currency normalization.

## Review framework

1. **Orientation and audit** — identify fiscal calendar, auditor and opinion,
   late filing, restatement, accounting-policy change, segment change, and any
   going-concern or internal-control language.
2. **MD&A and guidance** — separate price, volume, mix, currency, organic, and
   acquired growth; trace margin drivers, liquidity, capital allocation, and the
   specificity or hedging of forward statements.
3. **Statements** — reconcile income statement, balance sheet, and cash flow;
   test earnings-to-cash conversion, working capital, free cash flow, leverage,
   coverage, debt maturity, dilution, and non-GAAP adjustments.
4. **Notes and accounting quality** — examine revenue recognition, goodwill and
   impairment, taxes, stock compensation, leases, pensions, contingencies,
   related parties, commitments, customer/supplier concentration, and changes in
   critical estimates.
5. **Risk and governance** — compare added, removed, reordered, or expanded risk
   language; review legal/cyber/regulatory items, executive departures,
   compensation incentives, buybacks, and insider disclosures when evidenced.
6. **Comparative credibility** — compare the current period with the prior
   comparable period and prior guidance. Distinguish management claim, reported
   fact, calculated metric, and analytical interpretation.

Use `analysis_exec` for period changes, common-size statements, margins, DSO/DIO,
cash conversion, leverage, coverage, dilution, non-GAAP bridges, segment tables,
and comparable-period scoring. Align fiscal periods, units, currency, definitions,
and sign conventions. Never infer a missing line item from a summary feed.

## Output

Return an executive assessment; document identity and evidence scope; financial
health dashboard; revenue, margin, balance-sheet, liquidity, and cash-flow
analysis; accounting-quality findings; management-language changes; new or
elevated risks; red flags with severity and exact location; positives and watch
items; and the questions the next filing must resolve. If evidence is incomplete,
state what is unavailable and reduce confidence rather than filling gaps.

A requested table or report file may be created only in the analysis workspace
with `$VESTRY_OUTPUTS_DIR`, validated against the same inputs, and exposed with
`$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads by
exact `tool_search` and `use_tool`. Pass only required inputs shaped as
`{name, selection, evidence_ref}` to `analysis_exec`, choosing `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor` for issuer, form, period, unit,
currency, and source semantics. Publish derived results with `$VESTRY_RESULTS_PATH`,
including unit, currency when applicable, precision, rounding, period, and
`scope_relation="comparison"` for cross-period work. The runtime binds the
complete inherited data manifest and execution receipt explicitly. Continue running work with
`analysis_write`. Do not depend on runtime package installation or read private
storage, download filings from Python, or call an external provider from Python.
