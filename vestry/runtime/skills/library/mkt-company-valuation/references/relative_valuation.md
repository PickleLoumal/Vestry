# Relative valuation reference

Relative valuation applies observed peer multiples to a consistently defined
target metric. It is market-anchored but only as credible as the peer set,
normalization, and observation date.

## Peer selection

Use `web_search` to build a dated, cited peer set from issuer filings,
regulatory classifications, exchange or index methodology, and current business
descriptions. Do not use a hardcoded ticker list as current peer evidence.

Prefer comparability in:

- primary business model and revenue drivers;
- growth, margins, and capital intensity;
- geography, currency, and fiscal period;
- maturity and profitability;
- capital structure; and
- accounting treatment of stock compensation, leases, and exceptional items.

Record why every peer is included and any deliberate mismatch. Use multiple
peers when available; if only one defensible peer exists, describe the result as
a single-company comparison rather than a market range.

## Multiple selection

| Multiple | Typical use | Main incompatibility |
|---|---|---|
| P/E | Profitable equity comparison | Losses or non-comparable earnings |
| EV/Revenue | Early or low-profit operations | Large margin or business-mix differences |
| EV/EBITDA | Operating comparison across leverage | Financial institutions or inconsistent adjustments |
| EV/EBIT | Capital-intensive businesses | Non-comparable depreciation policy |
| P/B or P/TBV | Banks and insurers | Asset-light operating companies |
| P/FFO or P/AFFO | REITs | Non-real-estate businesses |

Forward multiples require a dated, attributed forecast. Never mix trailing
target metrics with forward peer multiples.

## Implied value

```text
implied_equity_value = peer_equity_multiple * target_equity_metric
implied_enterprise_value = peer_EV_multiple * target_operating_metric

net_debt = debt - cash
implied_equity_value = implied_enterprise_value
                       - net_debt
                       - minority_interest
                       - preferred_equity
                       + other_non_operating_assets
implied_price = implied_equity_value / diluted_shares
```

Compute peer median, relevant percentiles, and an explicit range in
`analysis_exec`. Do not apply an unexplained premium or discount. If growth,
margin, quality, or leverage differences justify a scenario adjustment, expose
the assumption and show both unadjusted and adjusted results.

## Structured execution

Pass only current-turn `{name, selection, evidence_ref}` inputs. Choose
`value` for one canonical quantity or literal, `record` for its complete
evidence row, or `result` for the full immutable tool result. Run them through
`analysis_exec` and read
each value with `$VESTRY_DATA_DIR`, and validate accounting basis, period, currency,
scale, and enterprise-versus-equity identity. Use `market_fx_rates` only for a
current point-in-time currency conversion; a historical normalization needs a
source-preserved FX observation for the relevant date. Publish multiples, peer statistics, implied
enterprise or equity value, and per-share range with `$VESTRY_RESULTS_PATH`, including
unit, currency, precision, rounding, fact period, and peer-set scope. The runtime
binds the complete inherited data manifest and execution receipt.

## Review gates

- Peer facts share a defensible observation date and metric definition.
- Outliers are shown and any exclusion has a stated reason.
- Net debt and diluted shares match the valuation date.
- Cross-currency values use an explicit, temporally appropriate FX observation.
- At least two compatible methods are shown when the evidence permits.
- Missing or incomparable metrics are unavailable, not coerced.
