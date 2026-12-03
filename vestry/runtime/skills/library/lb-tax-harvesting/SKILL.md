---
name: lb-tax-harvesting
display_name: Tax-loss harvesting analysis
domain: investing
version: "7"
priority: 46
description: "Analyze user-authorized unrealized losses, replacement exposure, and wash-sale timing without placing trades."
when_to_use: "Use for tax-loss harvesting, unrealized-loss review, wash-sale windows, or year-end US securities tax planning."
allowed_tools:
  - market_quote_history
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Tax-loss harvesting analysis

## Required domain method

Read [domain-method.md](domain-method.md) before evaluating any tax-loss
harvesting candidate. It is mandatory and owns lot scope, current-law inputs,
tax-benefit calculations, wash-sale analysis, replacement comparison,
reconciliation, limitations, and evidence.

Read transaction facts only from canonical ledger tools. If current positions,
tax lots, jurisdiction, account tax status, or prior purchases are incomplete,
ask the user rather than reconstructing them from price history. Use `web_search`
for current official tax guidance because tax rules are time-sensitive.

Use `vql_query` for recorded transactions and lot-level gain or loss when basis and proceeds are evidenced.
Use `analysis_exec` to model replacements and wash-sale windows across the supplied lots. Show assumptions and unresolved legal/tax
facts. This workflow must not place or propose trades.
