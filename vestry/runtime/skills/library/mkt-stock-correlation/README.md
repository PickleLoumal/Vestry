# Stock correlation

Measure historical co-movement among explicitly selected securities using one
aligned observation window.

## Runtime path

- Require named tickers, or use `web_search` to construct a cited peer universe
  from business, industry, geography, and listing facts.
- Fetch the selected securities once through `market_quote_history` using the
  widest common lookback and period grain required.
- Use `market_fx_rates` only for a current point-in-time conversion. A
  historical common-currency return requires a complete source-preserved FX
  series; otherwise keep returns in local currency or mark them unavailable.
- Use structured `analysis_exec` for date alignment, returns, Pearson or
  Spearman correlation, rolling windows, lead-lag exploration, clustering, and
  optional registered artifacts.

Resolve searchable reads by exact `tool_search` and `use_tool`. Pass only
current-turn `{name, selection, evidence_ref}` inputs. Choose `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read values with
`$VESTRY_DATA_DIR`, and publish coefficients and diagnostics with `$VESTRY_RESULTS_PATH`.
Include unit, precision, rounding, observation count, window, return definition,
missing-data policy, and comparison scope; the runtime binds the complete
complete inherited data manifest and execution receipt explicitly.

See `references/sector_universes.md` for peer-selection rules. Historical
correlation is not causation and is not a guarantee of future diversification.
