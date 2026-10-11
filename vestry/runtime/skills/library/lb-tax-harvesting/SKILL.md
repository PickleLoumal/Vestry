---
name: lb-tax-harvesting
display_name: Tax-loss harvesting analysis
domain: investing
version: "3"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
