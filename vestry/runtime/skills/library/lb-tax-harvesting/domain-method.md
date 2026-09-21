# Tax-loss harvesting analysis domain method

## Scope and required inputs

- Confirm taxpayer jurisdiction and status, tax year, account types, authorized
  accounts and related-party scope, security identifiers, lots, quantities,
  acquisition dates, adjusted basis, current prices, and planned sale date.
- Require complete purchase, sale, dividend-reinvestment, option, transfer, and
  corporate-action history across every account relevant under current law.
- Require current official rules for loss character, holding period, wash-sale
  or equivalent restrictions, netting, carryovers, and account-specific effects.
  Tax rates are user- or advisor-supplied current inputs, not embedded defaults.
- Replacement analysis requires the desired exposure, benchmark, tracking
  history, fees, liquidity, tax attributes, and explicit legal uncertainty over
  substantially identical treatment.

## Canonical domain definitions

- Adjusted basis is original basis plus or minus applicable commissions,
  corporate actions, prior disallowed losses, return of capital, and other
  jurisdictional adjustments.
- Realized gain/loss is net proceeds minus adjusted basis for the specific lot.
  Unrealized loss is a current-price estimate and has no tax effect until a
  recognized disposition.
- Tax benefit is incremental reduction in expected tax after character,
  netting, limitations, carryovers, timing, and future basis effects; it is not
  loss × headline rate in all cases.
- Wash-sale or analogous restrictions are determined from current official law,
  full account/related-party transaction scope, security relationship, and the
  statutory window. Parameterize the rule rather than treating old timing as
  permanent.
- Replacement quality is preservation of desired economic exposure after fees,
  spread, tax, tracking error, factor drift, and legal uncertainty.

## Ordered analysis workflow

1. Verify jurisdiction, applicable current guidance, account/tax status, tax
   year, marginal rate inputs, and relevant account/related-party scope.
2. Reconcile positions to lots, adjusted basis, quantities, corporate actions,
   current price, and holding period.
3. Calculate current lot-level unrealized results and identify candidate losses
   without aggregating unlike character or dates.
4. Search the full statutory lookback and planned forward window for purchases,
   reinvestments, option acquisitions, transfers, or related transactions that
   may disallow or defer loss.
5. Model tax effect after netting, limitations, carryovers, timing, and future
   basis; distinguish current cash benefit from deferred benefit.
6. Compare hold, harvest-with-cash, and replacement cases on exposure, expected
   tracking difference, fees/spread, risk, and legal uncertainty.
7. Rank only complete candidates and present conditional windows and evidence;
   do not place, propose, or schedule trades.

## Formulas and decision rules

- Lot market value = quantity × dated price × contract or share multiplier.
- Unrealized lot gain/loss = current market value - adjusted basis.
- Net sale result = quantity × execution-price assumption - transaction costs -
  adjusted basis.
- If losses are represented as negative amounts, simple gross tax benefit =
  -recognized deductible loss × applicable marginal rate. The modeled benefit
  must still apply current character, netting, limits, carryovers, and timing.
- Present value of tax benefit = expected future tax reduction discounted over
  the expected realization period under stated assumptions.
- Replacement active return = replacement total return - target exposure total
  return. Tracking error is annualized dispersion of active returns over a
  declared window.
- Economic benefit = present value of expected tax benefit - fees - spread -
  expected tracking/factor cost - other stated implementation costs.
- A candidate is incomplete when basis, dates, account scope, current official
  rule, or potentially matching transactions are unavailable. Do not rank it as
  eligible.

## Validation and reconciliation

- Tie lots to current positions and historical transactions; quantities and
  basis must reconcile through splits, mergers, spin-offs, transfers, options,
  assignments, return of capital, and prior adjustments.
- Use one as-of price/time and currency; reconcile FX treatment under the
  taxpayer's applicable basis rules.
- Verify holding period and gain/loss character from actual dates and current
  law, including suspended or special rules where applicable.
- Search all scoped accounts and automatic reinvestments for potentially
  matching acquisitions. Missing related-account visibility must be disclosed.
- Recalculate tax netting and carryover logic; keep immediate, deferred, and
  uncertain benefits separate.
- Validate replacement identity, benchmark, fees, liquidity, and tracking
  calculations. Never assert legal nonidentity from economic similarity alone.

## Scenario interpretation and limitations

- Compare no-harvest, recognized-harvest, disallowed/deferred-loss, and
  replacement-drift cases with current-law and advisor/user rate inputs.
- Tax law, taxpayer facts, substantially-identical interpretation, future gains,
  rates, and execution dates are uncertain and time-sensitive.
- Average cost cannot substitute for complete lot accounting where lot selection
  matters. Current positions alone cannot reveal prior or future wash-sale
  triggers.
- A similar replacement can diverge materially through concentration, factors,
  fees, dividends, liquidity, and market movement during the restricted period.
- The analysis is informational and read-only. It cannot guarantee recognition,
  tax savings, fills, or exposure preservation.

## Evidence-bearing output requirements

- State jurisdiction, tax year, account scope, as-of date, current official rule
  source/date, user/advisor tax inputs, and visibility limitations.
- Provide lot-level quantity, basis, price, unrealized result, holding period,
  character, candidate status, potential matching transactions, and the exact
  rule uncertainty.
- Show gross and modeled tax effects, netting/carryover/timing assumptions, fees,
  replacement exposure and tracking comparison, and economic-benefit sensitivity.
- Separate verified ledger facts, market observations, official rules, user tax
  facts, assumptions, and derived estimates.
- End with incomplete candidates, evidence still required, decision questions
  for a qualified tax professional, and a source appendix. Do not state that a
  transaction is legally safe or execute it.
