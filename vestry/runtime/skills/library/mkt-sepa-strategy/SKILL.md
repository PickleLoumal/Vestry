---
name: mkt-sepa-strategy
display_name: SEPA framework analysis
version: "2"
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

Resolve searchable reads by exact name with `tool_search` and invoke them with
`use_tool`. Use only evidence-backed or current-turn user inputs. Pass only needed
`{name, selection, evidence_ref}` inputs (choose `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result) to `analysis_exec`, read the typed value with
`$VESTRY_DATA_DIR`, and publish results with `$VESTRY_RESULTS_PATH` including unit,
currency when applicable, precision, rounding, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue running work
with `analysis_write`. Use `$VESTRY_OUTPUTS_DIR` and `$VESTRY_RESULTS_PATH` for a requested
chart or table file. Do not depend on runtime package installation or run shell commands, query private
storage, or call an external provider from Python.
