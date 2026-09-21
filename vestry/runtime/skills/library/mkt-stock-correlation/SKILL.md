---
name: mkt-stock-correlation
display_name: Stock correlation
version: "2"
priority: 50
description: "Measure relationships among named securities from one verified, aligned price-history window."
when_to_use: "Use for correlation between named tickers, related-price behavior, pair analysis, or diversification comparisons."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Stock correlation

Before applying this Skill, call `Skill` again with
`{"skill":"mkt-stock-correlation","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Require explicit tickers or use `web_search` to identify a cited peer universe.
Fetch all selected tickers once with `market_quote_history` using the same widest
lookback. Do not compare price series with different dates, currencies, or missing
observation treatment without disclosing the normalization. For a cross-currency
comparison, obtain dated conversion evidence with `market_fx_rates` and normalize
inside `analysis_exec`; never assume currency effects are immaterial.

Use `analysis_exec` to align dates, compute returns, Pearson/Spearman correlation,
rolling windows, lead-lag exploration, and optional scatter or heatmap artifacts.
Emit observation count and window beside every coefficient. Correlation is not
causation and historical co-movement is not a hedge guarantee.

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
