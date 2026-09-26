# Options payoff domain method

## Scope and required inputs

Represent the position as explicit legs. Each option leg requires call/put,
long/short, quantity, contract multiplier, strike, premium per unit, expiry, and
currency. Stock and cash legs require quantity and entry value. A strategy name
never supplies missing terms.

For pre-expiry theoretical values also require valuation timestamp, spot,
volatility for each leg, risk-free rate, dividend yield, and exercise style.
Load `references/strategies.md` for structure-specific checks and
`references/bs_code.md` for the theoretical model assumptions.

## Canonical domain definitions

- Expiry payoff is intrinsic value less premium and other position cash flows;
  pre-expiry theoretical value is a model estimate with time value.
- A strategy is the sum of its explicit legs. A label such as covered call or
  condor does not supply strike, quantity, collateral, or expiry terms.
- Premium is quoted as a positive per-unit amount; long/short direction controls
  its sign in P&L. Contract multiplier and quantity remain separate.
- Maximum gain/loss, break-even, and boundedness refer to a stated horizon and
  complete position, not an isolated option leg.

## Ordered analysis workflow

1. Normalize every option, stock, and cash leg and reconcile the initial net
   debit or credit.
2. Calculate each leg and aggregate expiry P&L over a grid that exposes every
   strike region and both tails.
3. Locate all break-even roots and classify maximum outcomes as finite,
   unbounded, or unavailable.
4. Apply structure-specific consistency checks without replacing the supplied
   legs with a textbook template.
5. When requested and supportable, calculate pre-expiry theoretical value and
   Greeks under one stated convention, then run spot/time/volatility scenarios.

## Formulas and decision rules

```text
call_intrinsic(S, K) = max(S - K, 0)
put_intrinsic(S, K) = max(K - S, 0)
leg_pnl = side * quantity * multiplier * (intrinsic - premium_per_unit)
strategy_pnl = sum(leg_pnl) + stock_or_cash_leg_pnl
```

Use `side = +1` for long and `-1` for short. Premiums stay positive quoted
amounts. Evaluate over a spot grid wide enough to expose all tails, locate every
break-even root, and classify maximum gain/loss as bounded or unbounded.

**Structure decision rules.**

- Vertical: same type and expiry, two actual strikes; validate strike order.
- Butterfly: use the supplied quantities and wing widths; broken wings can leave
  tail exposure.
- Iron condor: compute each wing separately when widths differ.
- Straddle/strangle: short versions retain large or unbounded tail risk.
- Covered call/collar/protective put: verify stock quantity against multiplier
  and contract count before calling the position covered or protected.
- Cash-secured put: require explicit collateral; payoff alone cannot prove it.
- Calendar: value both legs at one valuation time with separate expiries and
  volatility inputs. Do not claim one fixed joint-expiry maximum profit.

**Pre-expiry model.** For a Black-Scholes-compatible European option:

```text
d1 = [ln(S/K) + (r - q + sigma^2/2)T] / (sigma*sqrt(T))
d2 = d1 - sigma*sqrt(T)
call = S*exp(-qT)N(d1) - K*exp(-rT)N(d2)
put = K*exp(-rT)N(-d2) - S*exp(-qT)N(-d1)
```

Calculate delta, gamma, theta, vega, and rho only with named conventions and
units. Keep pre-expiry model value separate from expiry payoff. Invalid time,
volatility, or spot inputs produce an unavailable theoretical result rather than
silent clipping.

## Validation and reconciliation

- Validate positive strikes, quantities and multipliers, non-negative premiums,
  compatible expiry, currency, and valuation time.
- Reconcile net debit/credit from actual legs.
- Label assignment, early-exercise, liquidity, dividend, and model limitations.
- Confirm the aggregate payoff equals the sum of displayed leg payoffs at every
  reported grid point and every reported break-even is a sign change or exact root.

## Scenario interpretation and limitations

Expiry spot grids show contractual terminal outcomes. Pre-expiry grids depend on
volatility, rates, dividends, time, exercise style, assignment, and liquidity.
Stress spot, time, and volatility separately and jointly when they change the
decision. Do not infer dealer positioning, assignment timing, fill quality, or a
probability of profit from payoff geometry alone.

## Evidence-bearing output requirements

Return the leg table, net premium, break-evens, maximum outcomes, expiry payoff
at key prices, theoretical value/Greeks when appropriate, scenario grid, and
tail-risk explanation. Every contract input carries source/user-assumption status,
timestamp, currency, multiplier, and expiry. Any chart must derive from the same
calculated grid.
