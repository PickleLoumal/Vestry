---
name: fs-tax-loss-harvesting
display_name: Tax-loss harvesting
domain: finance
version: "6"
priority: 80
description: "Identify evidence-backed tax-loss harvesting candidates, model tax and exposure trade-offs, and document wash-sale review windows without executing trades."
when_to_use: "Use for unrealized-loss review, gain/loss budgeting, wash-sale screening, replacement-exposure analysis, or year-round tax-aware portfolio planning."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Tax-loss harvesting

Confirm tax jurisdiction and year, filing context, household and account scope,
complete taxable holdings and tax lots, purchase and sale history across every
relevant account, realized gains and losses, carryforwards, current prices,
fees, restrictions, and tax rates. Canonical Vestry reads may supply account or
transaction facts they actually own; they do not prove a complete brokerage
lot book. Missing household accounts, lots, elections, or reinvestment activity
make wash-sale clearance unavailable.

Use web_search for current official tax rules and effective dates, preferring
the responsible tax authority. Use market_quote_history for dated security
prices and market_fx_rates for explicit currency conversion. Do not state that
two securities are not substantially identical, that a loss is deductible, or
that a statutory limit applies without current jurisdiction-specific evidence.

Use `vql_query` to reconcile sourced quantities and basis, calculate lot gains or losses and rank candidates.
Use `analysis_exec` to apply the applicable tax character rules, construct lookback and forward review windows,
identify evidenced repurchases or reinvestments, and compare replacement
exposure and tracking risk when sufficient data exist. Estimated tax benefit
must show the rate and offset assumptions; keep deferred tax, economic loss,
fees, spread, and future basis effects separate.

This Skill
does not execute trades or determine legal tax treatment. If requested, create
a new CSV or workbook artifact for review.
