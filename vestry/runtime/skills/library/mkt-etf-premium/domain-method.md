# ETF premium and discount domain method

## Scope and required inputs

Confirm the fund, listing, share class, currency, market-price timestamp, NAV or
indicative-value timestamp, underlying-market session, and NAV publication lag.
A prior closing NAV is not a live indicative value.

Load `references/etf_premium_reference.md` for the complete premium method. Load
`references/gamma_squeeze_reference.md` only when the user asks whether options
hedging contributed to a move; it is not a default explanation.

## Canonical domain definitions

- Market price is the transacted or quoted value for one listed share; NAV per
  share is the fund's asset value for the matching share class and valuation time.
- Premium/discount is the price-to-NAV ratio minus one. An indicative value and
  an official closing NAV are different observations with different latency.
- Premium change describes price/NAV divergence; it does not establish arbitrage,
  mispricing, causation, or an executable return.

## Ordered analysis workflow

1. Align fund identity, share class, currency, per-share unit, and timestamps.
2. Reject a live comparison when only a stale or incomparable NAV is available.
3. Calculate the current gap and, when two aligned observations exist, decompose
   the market return into NAV movement and price-to-NAV ratio movement.
4. Compare with history or peers only after fund structure and sessions align.
5. Test competing explanations against dated evidence and disclose what remains
   unavailable.

## Formulas and decision rules

```text
premium_discount = market_price / nav_per_share - 1
absolute_gap = market_price - nav_per_share
```

Require positive NAV and matching share class, currency, per-share unit, and
comparable timestamps. A positive value is a premium and a negative value a
discount.

For two aligned observations, decompose the market return exactly:

```text
Q_t = market_price_t / nav_t
market_return = market_price_1 / market_price_0 - 1
nav_return = nav_1 / nav_0 - 1
ratio_return = Q_1 / Q_0 - 1
market_return = nav_return + ratio_return + nav_return * ratio_return
```

This identifies NAV movement versus a change in the price-to-NAV ratio; it does
not identify a cause.

## Validation and reconciliation

- State both price and NAV timestamps and any session mismatch.
- Mark premium unavailable when no comparable NAV exists.
- Do not label a premium as mispricing or a trade recommendation.
- Any convergence timeline is a scenario, not a promised forecast.
- The exact return decomposition must reconcile to the observed market return.

## Scenario interpretation and limitations

Peer or historical comparisons require compatible fund structure, asset class,
currency, valuation timestamps, and underlying-market sessions. Every historical
price needs a timestamp-compatible historical NAV; price alone cannot reconstruct
the premium series.

Test explanations against dated evidence: underlying market closure, stale NAV,
asset illiquidity, creation/redemption constraints, FX-session mismatch, fund
flows, and market-maker inventory or funding. Treat these as alternatives, not a
preselected narrative.

An options-hedging scenario additionally needs contract-level strike, expiry,
type, multiplier, open interest, volatility, spot, rate, dividend, and timestamp.
Dealer direction is a scenario unless directly evidenced.

An options-hedging scenario is conditional on the stated dealer-position and
volatility assumptions. A convergence scenario must show the assumed NAV path,
price path, transaction costs, liquidity, and timing; it is not a forecast.

## Evidence-bearing output requirements

Return the aligned observations, premium/discount, exact change decomposition,
historical or peer context when valid, competing explanations, availability and
lag caveats, and source evidence. Every price, NAV, FX observation, and options
input carries share class, currency, source, timestamp, and selected session.
