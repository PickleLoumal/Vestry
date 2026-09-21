---
name: lb-tax-harvesting
display_name: Tax-loss harvesting analysis
version: "2"
priority: 46
description: "Analyze user-authorized unrealized losses, replacement exposure, and wash-sale timing without placing trades."
when_to_use: "Use for tax-loss harvesting, unrealized-loss review, wash-sale windows, or year-end US securities tax planning."
allowed_tools:
  - ledger_transactions_query
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# Tax-loss harvesting analysis

## Required domain method

Read [domain-method.md](domain-method.md) before evaluating any tax-loss
harvesting candidate. It is mandatory and owns lot scope, current-law inputs,
tax-benefit calculations, wash-sale analysis, replacement comparison,
reconciliation, limitations, and evidence output.

Read transaction facts only from canonical ledger tools. If current positions,
tax lots, jurisdiction, account tax status, or prior purchases are incomplete,
ask the user rather than reconstructing them from price history. Use `web_search`
for current official tax guidance because tax rules are time-sensitive.

Use `analysis_exec` for lot gains/losses, candidate ranking, wash-sale date
windows, and exposure comparisons. Show assumptions and unresolved legal/tax
facts. This workflow is read-only and informational; it must not place or
propose trades or state that a tax outcome is guaranteed.

## Execution boundary

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
reads by exact name with `tool_search`, invoke them through `use_tool`, and pass
only needed current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result. Load inputs with
`$VESTRY_DATA_DIR`; publish results with `$VESTRY_RESULTS_PATH` including unit,
currency when applicable, precision, rounding, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt. Continue running work with
`analysis_write`. If a required fact is unavailable, narrow the conclusion.
