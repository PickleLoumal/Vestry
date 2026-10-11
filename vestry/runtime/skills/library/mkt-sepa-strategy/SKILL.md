---
name: mkt-sepa-strategy
display_name: SEPA framework analysis
domain: markets
version: "3"
priority: 50
description: "Apply a transparent SEPA trend framework to verified prices and cited company facts."
when_to_use: "Use for Minervini SEPA, trend template, VCP, stage analysis, pivot, breakout, or growth-stock setup questions."
allowed_tools:
  - market_quote_history
  - web_search
  - analysis_exec
  - analysis_write
---

# SEPA framework analysis

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-sepa-strategy","resource":"domain-method.md"}`. The companion
domain method is mandatory for method selection, calculations, validation, and
interpretation.

Fetch the longest required price window once with `market_quote_history`. Use
`web_search` for cited earnings, sales, float, and dated company catalysts. If
volume or relative-strength benchmark data is unavailable, mark that criterion
unassessed rather than inferring it from price alone.

Use `analysis_exec` for moving averages, slope, 52-week range position, volatility
contraction, relative returns, pivot/risk levels, and position-size illustrations.
List each criterion as pass, fail, or unavailable with its input window. Treat the
result as a framework assessment, not a buy/sell signal.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
