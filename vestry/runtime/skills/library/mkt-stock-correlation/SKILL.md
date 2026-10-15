---
name: mkt-stock-correlation
display_name: Stock correlation
domain: markets
version: "4"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
