# Initiating coverage quality checklist

## Evidence

- [ ] Issuer, security, as-of date, periods, currency, and units are explicit.
- [ ] Material facts use primary or clearly identified dated sources.
- [ ] Reported facts, management claims, outside expectations, user assumptions,
      and derived outputs are distinct.
- [ ] Missing observations remain unavailable.

## Model

- [ ] Historical statements and diluted shares reconcile.
- [ ] Cash, debt, retained earnings, depreciation, and balance sheet tie.
- [ ] Forecast drivers and scenarios are explicit.
- [ ] DCF and comps use consistent periods, currency, and accounting basis.
- [ ] Sensitivities cover the assumptions that materially drive value.

## Analysis runtime

- [ ] Every input is `{name, selection, evidence_ref}` with `value`, `record`, or
      `result` selected for the required evidence shape.
- [ ] Code reads selected JSON from `$VESTRY_DATA_DIR`.
- [ ] `$VESTRY_RESULTS_PATH` includes unit, currency when applicable, precision, rounding,
      and comparison scope.
- [ ] Files use `$VESTRY_OUTPUTS_DIR` and `$VESTRY_RESULTS_PATH`.

## Publication

- [ ] Thesis, variant view, valuation range, catalysts, risks, and monitoring
      observations agree with the model.
- [ ] Charts add decision information and retain source/period semantics.
- [ ] The evidence appendix covers every material external input.
- [ ] No private-provider, package-install, shell, or unsupported document
      runtime is claimed.
