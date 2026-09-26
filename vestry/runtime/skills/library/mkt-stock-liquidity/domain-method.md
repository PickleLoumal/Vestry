# Stock liquidity domain method

## Scope and required inputs

Fix the security, listing, currency, session, observation timestamp, historical
window, and proposed trade size. Liquidity is multidimensional: quoted spread,
trading activity, turnover, price impact, and order-book depth must remain
separate. Load `references/liquidity_reference.md` for detailed formulas and
interpretation gates.

## Canonical domain definitions

- Quoted spread, trading activity, turnover, realized/estimated price impact, and
  displayed depth are separate liquidity dimensions.
- ADV is share volume; ADDV is currency-denominated dollar volume. Turnover depends
  on whether the denominator is issued shares or public float.
- A measured quote or trade observation differs from a historical statistic and
  from a modeled impact scenario. None is an executable guarantee.

## Ordered analysis workflow

1. Align security/listing, session, currency, timestamps, and historical window.
2. Calculate only the dimensions supported by observed quotes, trades, volume,
   shares/float, and depth data; leave unsupported dimensions unavailable.
3. Compare current conditions with aligned historical distributions and compatible
   peers when requested.
4. For a proposed size, calculate participation and explicitly parameterized impact
   sensitivities over plausible trade schedules and volatility.
5. Interpret execution constraints without collapsing dimensions into one score.

## Formulas and decision rules

```text
midpoint = (ask + bid) / 2
quoted_spread = ask - bid
quoted_spread_percent = quoted_spread / midpoint
ADV = mean(daily_volume)
ADDV = mean(daily_price * daily_volume)
relative_volume = current_session_volume / comparable_average_volume
share_turnover = daily_volume / shares_outstanding
float_turnover = daily_volume / public_float
amihud = mean(abs(daily_return) / daily_dollar_volume)
participation_rate = order_size / ADV
impact_fraction = Y * volatility * sqrt(order_size / ADV)
estimated_cost_fraction = quoted_half_spread_fraction + impact_fraction
```

Require `ask >= bid`, positive midpoint and volume, and compatible sessions.
State whether turnover uses issued shares or float. `Y` is an explicit scenario
parameter, not a universal observed constant. A closing-price series cannot
establish live spread, executable size, or depth.

## Validation and reconciliation

- Separate current quote observations from historical averages.
- State lookback, current-session completeness, currency, and source time.
- Compare securities only over aligned windows and compatible units.
- Do not collapse partial dimensions into an unexplained liquidity score.
- Mark unsupported spread, depth, or impact dimensions unavailable.
- Recalculate each displayed ratio from aligned source observations and reconcile
  units, share/float denominator, session completeness, and modeled versus measured
  fields.

## Scenario interpretation and limitations

Impact cases vary order size, participation, volatility, session, and the explicit
`Y` parameter. They do not predict a fill or account for every order-book response,
gap, halt, news, or hidden-liquidity effect. Options analysis remains contract-
specific; equity volume cannot substitute for option-contract liquidity.
Options liquidity requires one identified contract, expiry, strike, multiplier,
bid/ask, volume or open interest, and timestamp. Order-book depth requires sourced
levels and quantities; do not reconstruct it from volume or market capitalization.

## Evidence-bearing output requirements

Return a dimension-by-dimension dashboard, data availability, spread and activity
metrics, turnover, requested size sensitivity, measured versus modeled fields,
practical execution limitations, and source timestamps. Every observation states
listing, session, currency, source, timestamp, window, and unit; every scenario
states order size, participation, volatility, impact parameter, and assumptions.
