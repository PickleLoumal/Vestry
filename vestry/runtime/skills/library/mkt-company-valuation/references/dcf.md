# Discounted cash flow reference

Use DCF only when the company has a defensible cash-flow basis and the required
inputs can be sourced or stated explicitly as assumptions. For banks and similar
balance-sheet businesses, prefer an equity-income or book-value method. For
pre-revenue or strongly cyclical businesses, present DCF only as a wide,
assumption-led scenario.

## Evidence inputs

Gather dated observations with Vestry tools:

- filed revenue, operating income, taxes, depreciation and amortization,
  capital expenditure, working-capital changes, and cash flow;
- management guidance and material accounting-scope changes;
- cash, debt, non-operating assets or liabilities, diluted share count, and
  reporting currency;
- current price from `market_quote_history`;
- current macro context or a risk-free proxy from `market_macro_indicators`
  when its returned identity fits the valuation; and
- any external ERP or peer assumption from an identifiable `web_search` source.

Keep fiscal period, accounting basis, currency, units, and retrieval date beside
each input. A model assumption is not upgraded to a company fact.

## Core model

For an unlevered model, a common cash-flow identity is:

```text
FCFF_t = EBIT_t * (1 - tax_rate_t) + D&A_t - capex_t - delta_NWC_t
PV_FCFF = sum(FCFF_t / (1 + WACC)^t)
terminal_value = FCFF_(n+1) / (WACC - terminal_growth)
enterprise_value = PV_FCFF + terminal_value / (1 + WACC)^n
equity_value = enterprise_value + cash + non_operating_assets
               - debt - non_operating_liabilities
value_per_share = equity_value / diluted_shares
```

Require `WACC > terminal_growth`. State whether cash flow is FCFF or FCFE and
do not mix enterprise and equity bridges. Forecast drivers must identify their
basis: historical normalization, management guidance, external expectation, or
explicit scenario assumption.

## Structured execution

Pass only current-turn `{name, selection, evidence_ref}` inputs. Choose
`value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Run them through
`analysis_exec`.
Inside the program, read each typed value with `$VESTRY_DATA_DIR`.
Validate compatible currency, units, period grain, and fiscal calendar before
calculation. Publish each answerable result with `$VESTRY_RESULTS_PATH`, including unit,
currency, precision, rounding, and scenario or comparison scope. The runtime
binds the complete inherited data manifest and execution receipt.

A complete run normally emits forecast cash flows, forecast-period present
value, terminal value, enterprise value, equity value, per-share value, and a
clearly scoped price comparison. Run base, downside, and upside sensitivities
over the material drivers instead of expressing one point estimate as certainty.

## Review gates

- Terminal value share of enterprise value is disclosed.
- Net debt and diluted-share definitions match the valuation date.
- Negative or unstable cash flow is not hidden by a terminal-value assumption.
- Cross-currency facts use an explicit FX observation appropriate to their
  valuation date; a current rate does not stand in for a historical series.
- Missing inputs produce an unavailable method, not a fabricated default.
