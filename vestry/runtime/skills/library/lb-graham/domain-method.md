# Graham value analysis domain method

## Scope and required inputs

- Define issuer, share class, sector, valuation date, reporting currency,
  diluted shares, historical period, and whether the question is a net-net,
  liquidation, earnings-stability, or broad deep-value screen.
- Require current and prior balance sheets, income and cash-flow statements,
  current-asset composition, total liabilities and senior claims, debt
  maturities, share history, dividends, and dated market price.
- Liquidation haircuts, realization costs, tax effects, off-balance-sheet
  claims, and catalyst assumptions must be explicit and sourced or labeled.
- NCAV is generally unsuitable for financial institutions and other structures
  whose assets and liabilities require specialized valuation. Missing current-
  asset detail or claims prevents a defensible liquidation estimate.

## Canonical domain definitions

- Reported NCAV = current assets - total liabilities and senior claims under a
  declared claim policy.
- Adjusted NCAV applies explicit, asset-specific recovery assumptions before
  deducting claims in full unless a supported alternative recovery exists.
- Net-net compares market capitalization with a defensible NCAV or adjusted
  NCAV. The classic two-thirds-of-NCAV rule is a historical screening heuristic,
  not a canonical fair-value estimate.
- Liquidation value is a scenario, not book value. Receivables, inventory,
  restricted cash, leases, pensions, contingencies, and realization costs
  require separate treatment.
- Earnings stability, balance-sheet trajectory, cash conversion, dilution,
  dividend support, and catalyst path determine whether cheapness may be
  realizable or a value trap.
- A score summarizes a disclosed screen. It does not replace the underlying
  assets, claims, and deterioration evidence.

## Ordered analysis workflow

1. Confirm sector fit and reconcile statement dates, accounting basis, currency,
   shares, corporate actions, and restatements.
2. Build reported current assets and claims from source line items; identify
   restricted, pledged, doubtful, obsolete, or nonrealizable amounts.
3. Calculate reported NCAV and per-share NCAV, then build asset-specific
   liquidation cases with explicit recovery assumptions and costs.
4. Analyze multi-period earnings, operating cash flow, working capital,
   leverage, maturities, dividends, dilution, receivables quality, inventory,
   and NCAV trajectory.
5. Test value-trap mechanisms: asset shrinkage, cash burn, claims growth,
   receivables outpacing sales, dilution, insider/ownership change, industry
   decline, governance, and absent catalysts.
6. Compare dated market capitalization and price with reported and adjusted
   ranges; assess waiting cost and plausible realization horizon.
7. Provide a conditional deep-value conclusion, required catalyst/evidence, and
   reasons the discount could persist or widen.

## Formulas and decision rules

- Reported NCAV = total current assets - total liabilities - separately
  identified senior claims not already included.
- Adjusted current assets = sum of asset_i × recovery_i. Adjusted NCAV =
  adjusted current assets - claims - realization costs/taxes.
- NCAV per diluted share = NCAV / diluted shares. Market-to-NCAV =
  market capitalization / NCAV when NCAV is positive.
- Current ratio = current assets / current liabilities. Debt coverage and
  liquidity ratios use explicitly matched claims and assets.
- PE = dated market price / compatible diluted EPS; PB = market capitalization /
  common book equity; dividend yield = trailing regular dividend / dated price.
- Cash conversion uses operating cash flow or FCF relative to earnings under a
  declared period and treatment.
- NCAV trajectory = current NCAV per share / prior comparable NCAV per share - 1.
- Recovery coefficients are scenario assumptions. Show reported, base recovery,
  and adverse recovery values; never call one haircut canonical.
- If a score is requested, disclose dimensions, weights, thresholds,
  missing-data policy, and any value-trap override. A screen is incomplete when
  required statements or claims cannot be reconciled.

## Validation and reconciliation

- Confirm assets = liabilities + equity and cash bridges between balance sheet
  and cash flow; reconcile net income to operating cash flow.
- Sum current-asset components to reported current assets and liabilities/debt/
  other claims to the reported totals, explaining material residuals.
- Reconcile diluted shares and market cap to dated price; adjust for splits,
  issuance, buybacks, convertibles, and preferred claims.
- Align all periods and currency. Use actual report dates and identify lagged or
  restated comparisons.
- Validate recovery assumptions against asset quality, aging, collateral,
  inventory obsolescence, restrictions, and industry conditions.
- Recalculate reported and adjusted NCAV, per-share values, price bands, and
  sensitivity cases. Do not score when material reconciliation fails.

## Scenario interpretation and limitations

- Scenarios vary recoveries, claims, realization costs, time, cash burn, asset
  shrinkage, dilution, and catalyst timing. Industry-cycle evidence informs,
  but does not silently overwrite, recovery assumptions.
- Book values may be stale or nonrecoverable; off-balance-sheet obligations and
  control limitations can consume apparent value.
- Cheap securities can remain cheap indefinitely or deteriorate faster than
  realization. Historical earnings and dividends do not guarantee a catalyst.
- NCAV is not a going-concern DCF and does not capture valuable intangibles well;
  nor should unsupported intangibles be added to a liquidation case.
- A statistical screen or classic heuristic is not a trade recommendation or
  guaranteed margin of safety.

## Evidence-bearing output requirements

- State sector fit, scope, valuation date, currency, statement periods, diluted
  shares, and claim policy.
- Present source current assets and liabilities, reported NCAV, recovery
  assumptions, adjusted liquidation ranges, per-share values, dated market
  comparison, earnings/cash-flow stability, and balance-sheet trajectory.
- Identify every value-trap signal, catalyst or lack thereof, waiting cost,
  realization horizon, and disconfirming evidence.
- Show formulas, units, source line items, reported-versus-assumed status, and
  sensitivity. If scoring is requested, show each component rather than only a
  total.
- End with a conditional conclusion, reconciliation exceptions, unavailable
  inputs, and a source appendix. Keep metric evidence distinct from action or
  position-size advice.
