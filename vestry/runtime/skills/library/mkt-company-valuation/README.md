# Company valuation

This skill triangulates a public company's value with DCF, comparable-company,
and sum-of-the-parts methods. It keeps sourced observations separate from model
assumptions and omits methods whose required inputs are unavailable.

## Runtime path

- Use `web_search` for issuer filings, regulatory disclosures, share count,
  debt, cash, segment data, management guidance, and dated peer facts.
- Use `market_quote_history` for current and historical market prices.
- Use `market_macro_indicators` only for explicit current macro context that
  the valuation actually requires.
- Use structured `analysis_exec` for normalization, DCF, comparable multiples,
  enterprise-to-equity bridges, SOTP, sensitivities, and blended ranges.

Searchable reads are resolved by exact name through `tool_search` and executed
through `use_tool`. Analysis receives only current-turn `{name, selection, evidence_ref}`
inputs, reads each value with `$VESTRY_DATA_DIR`, and publishes answerable outputs with
`$VESTRY_RESULTS_PATH`. Every output declares unit, currency when applicable, precision,
rounding, and comparison scope; the runtime binds the complete inherited data manifest and execution receipt.

## Method references

- `references/dcf.md` — forecast, discount-rate, terminal-value, and sensitivity
  requirements.
- `references/relative_valuation.md` — peer selection and multiple normalization.
- `references/sotp.md` — segment valuation and corporate-level adjustments.
- `references/wacc_erp_rates.md` — dated rate inputs and WACC construction.

This is an analytical estimate, not an executable trade recommendation.
