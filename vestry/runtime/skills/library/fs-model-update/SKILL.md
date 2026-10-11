---
name: fs-model-update
display_name: Financial model update
domain: finance
version: "4"
priority: 52
description: "Update an evidenced financial-model analysis for new actuals, guidance, macro data, or assumptions while preserving prior-versus-current lineage."
when_to_use: "Use after earnings, guidance changes, macro updates, transactions, or assumption revisions to refresh forecasts and valuation."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Financial model update

Confirm company/security identity, model type, model as-of date, reporting
currency, fiscal calendar, update trigger, prior model revision, and requested
output. Require the prior assumptions, formulas, and outputs needed to reproduce
the affected schedules as current-turn evidence. Do not claim to update an
opaque workbook from a screenshot or summary.

Use web_search for the exact issuer release, filing, guidance, transaction, or
other event, preferring issuer and regulator sources. Use canonical market reads
for dated prices, FX, and macro observations. Reconcile GAAP versus adjusted,
instant versus duration facts, restatements, segments, diluted shares, and
one-time items before changing a forecast.

Use analysis_exec to reproduce the prior case, replace evidenced actuals or
explicit assumptions, recalculate linked schedules, and compare prior versus
updated revenue, margins, earnings, cash flow, balance sheet, valuation, and
scenario outputs. Enforce all model tie-outs represented in the source model.
Keep reported facts, prior assumptions, revised assumptions, formulas, and
outputs separate. Every change must have a reason and an affected-output bridge.

Return the update scope, source reconciliation, actual-versus-prior table,
assumption change log, forecast bridge, valuation effect, thesis impact, risks,
and unresolved model gaps. If requested, create a new versioned workbook or
report artifact; never overwrite or directly operate the source workbook.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
