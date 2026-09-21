# Company valuation domain method

## Scope and required inputs

Fix the valuation date, security and share class, reporting currency, fiscal
calendar, diluted share definition, and whether the user needs intrinsic value,
market-relative value, segment value, or a triangulated range. Keep reported
facts, dated market observations, external forecasts, and analyst assumptions in
separate input groups.

Required bridge facts are cash, interest-bearing debt, preferred equity,
minority interests, other non-operating assets or claims, and diluted shares.
Never mix enterprise-value and equity-value inputs.

## Canonical domain definitions

- Enterprise value represents the operating assets available to all capital
  providers; equity value is the residual attributable to common equity after
  the complete non-operating asset and senior-claim bridge.
- DCF is an intrinsic method, trading comparables are a market-relative method,
  and SOTP values economically distinct segments before the parent bridge.
- FCFF excludes financing flows; WACC uses market-value capital weights; diluted
  shares must match the securities reflected in the equity bridge.
- Reported facts, dated market observations, external forecasts, user assumptions,
  formulas, and derived values remain separate evidence classes.

## Ordered analysis workflow

1. Test method applicability. Use DCF when normalized cash flow and forecast
  drivers are defensible. For
  banks and insurers prefer equity-income or book-value methods; for pre-revenue
  or highly cyclical businesses, DCF is an assumption-led range.
2. Use trading comparables when a genuinely comparable, dated peer set and
  consistently defined target metrics exist. Match trailing with trailing and
  forward with forward.
3. Use SOTP only when segment disclosure is economically meaningful and can be
  reconciled to consolidated results.
4. Build each applicable method independently, reconcile its operating basis,
  then complete one enterprise-to-equity bridge and diluted per-share result.
5. Omit a method whose core inputs are unavailable. Two compatible methods are
  preferable to a mechanically blended third method.

For detailed construction, load `references/dcf.md`,
`references/relative_valuation.md`, `references/sotp.md`, and
`references/wacc_erp_rates.md` as the selected methods require.

## Formulas and decision rules

```text
FCFF_t = EBIT_t * (1 - tax_rate_t) + D&A_t - capex_t - delta_NWC_t
PV_FCFF = sum(FCFF_t / (1 + WACC)^t)
terminal_value = FCFF_(n+1) / (WACC - terminal_growth)
enterprise_value = PV_FCFF + terminal_value / (1 + WACC)^n

cost_of_equity = risk_free_rate + beta * equity_risk_premium + explicit_premia
after_tax_cost_of_debt = pre_tax_cost_of_debt * (1 - marginal_tax_rate)
WACC = E/(D+E) * cost_of_equity + D/(D+E) * after_tax_cost_of_debt

equity_value = enterprise_value + cash + non_operating_assets
               - debt - preferred_equity - minority_interest
               - other_non_operating_claims
value_per_share = equity_value / diluted_shares
```

Require `WACC > terminal_growth`. For comparables, apply equity multiples to
equity metrics and enterprise multiples to operating metrics, then perform the
same bridge. For SOTP, value each segment on one aligned period, reconcile
eliminations and corporate items once, and then bridge to parent equity.

## Validation and reconciliation

- Reconcile units, currency, fiscal period, accounting basis, and valuation date.
- Disclose terminal value as a share of enterprise value.
- State peer inclusion, exclusions, outliers, and observation dates.
- Reconcile segment totals, eliminations, ownership, and parent claims for SOTP.
- Confirm that any weighted range can be reconstructed from independently shown
  method results and stated evidence-quality weights.

## Scenario interpretation and limitations

Show each method independently before any blend. Explain weights from method
fitness and evidence quality rather than selecting them to reach a target.
Run downside/base/upside cases and sensitivities over the material drivers:
growth, margin, WACC, terminal growth, peer multiple, net debt, and diluted
shares. Show both unadjusted and explicitly adjusted comparable results.

## Evidence-bearing output requirements

Return the method applicability, input table, forecast or peer assumptions,
enterprise-to-equity bridge, per-share range, sensitivities, evidence gaps, and
comparison with the dated market price. Every external input carries a source
and date; every output names its formula, method, currency, period, and scenario.
Do not treat a valuation gap as a catalyst, timing forecast, or trade signal.
