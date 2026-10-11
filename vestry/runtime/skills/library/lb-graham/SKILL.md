---
name: lb-graham
display_name: Graham value analysis
domain: investing
version: "3"
priority: 46
description: "Evaluate balance-sheet value, earnings stability, leverage, and margin of safety using cited filings and market prices."
when_to_use: "Use for Graham, net-net, NCAV, cigar-butt, liquidation value, or deep-value analysis."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Graham value analysis

## Required domain method

Read [domain-method.md](domain-method.md) before applying the Graham framework.
It is mandatory and owns NCAV, liquidation, stability, reconciliation,
value-trap, scenario, and evidence methodology. Also read
[references/scoring.md](references/scoring.md) before every analysis; it owns
the mandatory screening dimensions even when no synthetic score is requested.
Read [references/output.md](references/output.md) before producing a full report;
it is not required for a narrowly scoped question.

Use `web_search` for the latest filed current assets, liabilities, debt, share
count, earnings history, and dividends. Use `market_quote_history` for dated
market price context. Reconcile reporting periods, currency, corporate actions,
and diluted shares before comparing value to price.

Use `analysis_exec` for NCAV, working-capital adjustments, valuation ratios,
coverage, stability tests, and margin-of-safety ranges. Report value-trap risks
and missing liquidation adjustments; do not treat a screen as a recommendation.

## Execution boundary

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
