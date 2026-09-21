# DCF troubleshooting

## Missing or incompatible inputs

Do not fill a missing company fact with a generic default. State which filed
period, unit, currency, share count, debt/cash observation, or forecast
assumption is missing. If periods or definitions differ, either reconcile them
with cited inputs in `analysis_exec` or omit the affected method.

## Calculation failures

Inspect the structured execution error and correct the code or evidence inputs.
Verify the enterprise-to-equity bridge, discount periods, terminal-value timing,
tax convention, working-capital sign, and diluted shares. A failed execution is
not replaced with model arithmetic.

## Spreadsheet artifacts

Create workbooks only inside `$VESTRY_OUTPUTS_DIR`. Validate key formulas and
reconciliations in the same Python execution before `$VESTRY_RESULTS_PATH`.
Formula errors, missing sources, or a sensitivity center that does not match the
base case must be corrected before delivery. There is no separate shell
validator or Office runtime.

## Unstable conclusions

When value depends heavily on terminal growth, WACC, cyclically elevated margins,
or an uncited forecast, widen the range and say why. If an essential observation
cannot be sourced, describe the incomplete analysis instead of publishing a
precise implied price.
