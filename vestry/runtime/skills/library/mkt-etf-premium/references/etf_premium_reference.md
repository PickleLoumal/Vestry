# ETF premium and discount reference

## Required observations

A valid comparison needs:

- ETF share-class and listing identity;
- market price and exact market timestamp;
- NAV or indicative value and its exact valuation timestamp;
- matching currency and per-share unit;
- source identity and retrieval time; and
- trading-session and publication-lag context.

Use `market_quote_history` for the market price. Use `web_search` for a dated
sponsor or exchange NAV observation. Never substitute an unrelated share class,
an undated summary, or a prior closing NAV for a live indicative value.

## Core calculation

```text
premium_discount = (market_price - nav_per_share) / nav_per_share
premium_discount_percent = premium_discount * 100
```

A positive result is a premium and a negative result is a discount. Validate
that NAV is positive and that both values use the same currency, scale, share
class, and comparable timestamp.

Run the formula in `analysis_exec` with current-turn
`{name, selection, evidence_ref}` inputs. Choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. Read values through
`$VESTRY_DATA_DIR` and publish price, NAV, absolute gap, and
premium/discount through `$VESTRY_RESULTS_PATH` with currency, percentage unit,
precision, rounding, timestamp, and comparison scope. The runtime binds the
the complete inherited data manifest and execution receipt.

## Mechanism and interpretation

Authorized participants can normally exchange creation units for underlying
assets or cash, helping align market price and NAV. Divergence can persist when:

- the underlying market is closed while the ETF trades;
- underlying assets are illiquid or price discovery is impaired;
- creation/redemption is restricted, costly, or delayed;
- FX markets and local markets have different sessions;
- the NAV is stale relative to the traded price; or
- market makers face unusual inventory, funding, or hedging constraints.

These are mechanisms, not current-event conclusions. Use dated `web_search`
evidence before attributing a specific divergence to one of them.

## Historical comparison

For a historical premium series, every market-price observation needs a
timestamp-compatible historical NAV observation. Price history alone cannot
reconstruct NAV. If the sponsor or exchange does not publish the needed series,
report historical premium analysis as unavailable.

Use peer comparisons only when valuation timestamp, underlying-market session,
currency, structure, and asset class are comparable. Do not use uncited category
thresholds as universal definitions of normal.

## Output contract

Report:

- market price and timestamp;
- NAV or indicative value and timestamp;
- premium or discount with availability state;
- data-lag and market-session mismatch;
- source-backed mechanism context; and
- explicit uncertainty or missing observations.

A premium is not itself evidence of mispricing or a recommendation to trade.
