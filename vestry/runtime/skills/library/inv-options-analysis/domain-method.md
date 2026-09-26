# Options analysis domain method

## Scope and required inputs

- Resolve underlying, venue, underlying and option currency, contract multiplier,
  deliverable, option style, settlement, strike, expiration and timezone, call
  or put, position side, quantity, and as-of timestamp.
- Require a timestamped bid/ask chain with volume, open interest, implied
  volatility, and Greeks or sufficient inputs to reproduce them. Also require
  synchronized underlying price, dividend or borrow assumptions, rate curve,
  corporate actions, and trading calendar.
- Strategy analysis requires every leg, side, quantity, price, strike,
  expiration, multiplier, fees, and assignment constraints. Portfolio analysis
  additionally requires existing underlying and option positions.
- Outlook, event dates, target range, risk budget, and volatility assumptions
  must be supplied or explicitly modeled. Underlying prices alone cannot support
  option-chain, flow, IV, Greek, or strategy claims.

## Canonical domain definitions

- Option premium = intrinsic value + extrinsic value. Call intrinsic value is
  max(spot - strike, 0); put intrinsic value is max(strike - spot, 0).
- Moneyness is defined from spot/forward and strike under a stated convention.
  ITM probability is not identical to delta.
- Delta, gamma, theta, vega, and rho are local sensitivities under a specified
  model and unit convention, not guaranteed P&L.
- Implied volatility is the volatility that reconciles a model price to a
  market quote. Historical or realized volatility is computed from observed
  returns over a declared window.
- Open interest is outstanding contracts; volume is current-period trading.
  Neither identifies buyer direction, opening/closing intent, or informed flow
  without transaction-level evidence.
- Defined-risk means maximum loss is bounded by contract terms under the modeled
  settlement; it does not eliminate liquidity, gap, early-assignment, or
  operational risk.

## Ordered analysis workflow

1. Validate contract identity, deliverable, style, multiplier, quotes, timestamps,
   corporate actions, and chain completeness.
2. Select executable price convention and quantify spread/liquidity rather than
   using stale last trades.
3. Reproduce intrinsic/extrinsic value, implied volatility and Greeks where
   model inputs permit; document model and day-count conventions.
4. Analyze IV against realized volatility, its own history, term structure, and
   strike skew using consistent snapshots.
5. Map the user's directional, volatility, timing, income, or hedge objective to
   candidate structures; reject structures whose required data or loss bounds
   are unavailable.
6. Calculate leg and strategy payoff, breakevens, net Greeks, scenario P&L,
   assignment/exercise exposure, and capital or collateral needs.
7. Stress spot, volatility, time, dividends, rates, and liquidity jointly,
   including event and expiration behavior, then state monitoring and exit
   conditions as analysis assumptions rather than orders.

## Formulas and decision rules

- Long call expiration P&L per share = max(S_T - K, 0) - premium paid.
- Long put expiration P&L per share = max(K - S_T, 0) - premium paid. Short-leg
  P&L is the negative of the matched long-leg payoff before fees.
- Multi-leg expiration P&L = sum of signed quantity × multiplier × leg payoff,
  minus total fees and other declared costs.
- Long-call breakeven at expiration = strike + premium; long-put breakeven =
  strike - premium. Multi-leg breakevens are solved from aggregate payoff.
- IV rank = (current IV - lookback minimum) / (lookback maximum - lookback
  minimum), undefined when the range is zero. IV percentile is the fraction of
  lookback observations below current IV.
- Realized volatility is the annualized sample standard deviation of returns
  using a stated window and annualization basis.
- Expected move from a straddle is an option-price-implied heuristic:
  straddle premium / spot for the matched expiry. It is not automatically a
  one-standard-deviation interval.
- Net Greek = sum of leg Greek × signed quantity × multiplier, plus underlying
  delta where applicable. Model scenario P&L must include nonlinear repricing,
  not only a first-order Greek sum for large shocks.
- Select a structure only after matching direction, magnitude, timing,
  volatility view, maximum loss, assignment risk, liquidity, and collateral.
  No universal IV threshold or position-size rule is canonical.
- Compare structures by economic role: outright options or verticals for a
  bounded directional view; straddles/strangles for two-sided move exposure;
  calendars/diagonals for term-structure exposure; and covered calls, protective
  puts, or collars only when the matching underlying position is in scope.
  Structure names never substitute for leg-level payoff and risk analysis.

## Validation and reconciliation

- Enforce bid <= ask, nonnegative extrinsic value within quote tolerance, valid
  expiration, strike and multiplier, and synchronized chain/underlying times.
- Reconcile option symbols to contract specifications and corporate-action
  adjustments. Adjusted deliverables are not standard one-hundred-share
  contracts unless the specification says so.
- Verify each strategy leg is represented once with correct sign, quantity,
  premium, multiplier, and expiration; net premium and payoff extrema must tie.
- Reprice selected contracts from documented inputs and explain residuals to
  market mid, bid, or ask. Keep vendor Greeks and reproduced Greeks distinct.
- Test payoff at far-down, each strike, each breakeven, and far-up spot; confirm
  maximum profit/loss claims and identify unbounded tails.
- Check American early exercise, ex-dividend timing, pin risk, cash/physical
  settlement, margin, and short-assignment paths where relevant.

## Scenario interpretation and limitations

- Use a spot-volatility-time grid and event cases. State whether scenarios hold
  skew, term structure, rates, dividends, and borrow constant or reprice them.
- Expiration payoff is not mark-to-market P&L before expiry. Greeks change with
  spot, time, and volatility and can fail as linear approximations.
- IV versus realized volatility does not alone create an edge; volatility risk
  premium, jumps, skew, transaction costs, and hedging matter.
- Historical event moves are small samples. Max-pain, open-interest magnets,
  unusual activity, or dealer-gamma claims require specialized evidence and
  cannot be inferred from the underlying series.
- Wide spreads, stale chains, missing dividends/borrow, or incomplete contract
  specs require an incomplete result, not fabricated strikes or Greeks.

## Evidence-bearing output requirements

- State the contract and market snapshot with underlying price/time, quote
  convention, chain time, multiplier, deliverable, style, settlement, and source.
- Present IV/realized-volatility context, term structure, skew, selected Greeks,
  strategy legs, net premium, breakevens, max gain/loss where bounded, net
  Greeks, and collateral assumptions.
- Include payoff and mark-to-market scenario tables across spot, volatility, and
  time, with fees, dividends, rates, and model assumptions.
- Separate market observations, vendor analytics, reproduced calculations, user
  views, and analyst interpretations. Identify unavailable inputs explicitly.
- End with assignment, liquidity, event, gap, volatility-crush, and model risks
  plus invalidation conditions and evidence lineage. Do not present hypothetical
  structures as executable quotes or orders.
