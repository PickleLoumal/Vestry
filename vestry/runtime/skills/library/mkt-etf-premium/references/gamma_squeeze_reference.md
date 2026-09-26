# ETF option-hedging and premium decomposition

Use this framework only when the user asks whether option positioning may have
contributed to an ETF move or premium. A price move alone does not establish a
gamma squeeze.

## Exact return decomposition

Let `P` be ETF market price, `N` be NAV per share, and `Q = P / N` be the
price-to-NAV ratio. For two comparable timestamps:

```text
market_return = P1 / P0 - 1
nav_return = N1 / N0 - 1
ratio_return = Q1 / Q0 - 1
market_return = nav_return + ratio_return + nav_return * ratio_return
```

This separates underlying-NAV movement from change in the price-to-NAV ratio
without inventing a causal residual. Run the calculation in `analysis_exec`
only when both price and NAV observations are aligned by share class, currency,
and timestamp.

## Evidence needed for an option-hedging analysis

Use `market_quote_history` for the ETF price series and `web_search` for
dated, identifiable public observations of:

- option contract, expiry, strike, type, multiplier, open interest, and
  observation timestamp;
- implied volatility or another explicitly stated volatility input;
- underlying price at the same valuation time;
- risk-free rate and dividend yield when theoretical gamma is calculated;
- NAV or indicative value; and
- creation/redemption or liquidity conditions relevant to the episode.

Do not reconstruct an option chain, open interest, dealer position, or NAV from
price history. If the source does not establish who is long or short the
options, label dealer-sign assumptions as scenarios rather than observations.

## Gamma framework

For a Black-Scholes-compatible European option:

```text
d1 = [ln(S/K) + (r - q + 0.5*sigma^2)*T] / (sigma*sqrt(T))
gamma = exp(-q*T) * normal_pdf(d1) / (S*sigma*sqrt(T))
dollar_gamma_per_1pct =
    gamma * open_interest * contract_multiplier * S^2 * 0.01
```

Aggregate only contracts that share a clearly defined observation time. State
the sign convention explicitly. A gross magnitude assumes no dealer direction;
a signed scenario applies a documented or hypothetical customer/dealer
position convention. Never present a signed aggregate as observed dealer
inventory without evidence.

Use current-turn `{name, selection, evidence_ref}` inputs. Choose `value` for
one canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Run them in `analysis_exec` and
load each
typed value with `$VESTRY_DATA_DIR`, and publish answerable components through
`$VESTRY_RESULTS_PATH` with currency, unit, precision, rounding, expiry, and scenario
scope. The runtime binds the complete inherited data manifest and execution receipt.

## Interpretation gates

Evidence for an option-hedging contribution is stronger when all of the
following are present:

- material, dated option exposure concentrated near spot and near expiry;
- a stated sign convention and sensitivity analysis;
- turnover or liquidity capable of making the estimated hedge flow material;
- a contemporaneous premium or price-to-NAV divergence; and
- dated source evidence linking the episode to option activity.

Alternative explanations include underlying-asset repricing, market-session
mismatch, ordinary fund flows, stale NAV, liquidity stress, or news. Compare
them rather than selecting a gamma narrative by default.

Creation/redemption, option expiry, and flow normalization operate on uncertain
timelines. Present any convergence path as a scenario, not a promised forecast.
