# Peer-universe construction

The universe is part of the analysis contract. Select it before computing
correlations and preserve the source and rationale for every inclusion.

## Preferred routes

1. **User-specified universe** — use the named securities exactly, after
   resolving ticker, exchange, share class, and currency.
2. **Cited operating peers** — use `web_search` for issuer filings, exchange
   classifications, index methodology, or another identifiable public source.
3. **Thematic expansion** — add suppliers, customers, substitutes, or linked
   assets only when the user asks for an ecosystem analysis and the relationship
   is sourced.
4. **Benchmark controls** — add a broad-market, sector, rate, commodity, or FX
   series only when it tests a stated hypothesis.

Do not use a hidden screener, static fallback ticker list, or remembered sector
membership as current evidence.

## Selection dimensions

Prefer peers that are comparable across:

- primary business model and revenue drivers;
- industry and relevant end market;
- geography and trading session;
- market-cap and maturity profile;
- listing type and share class; and
- quote currency.

Record deliberate mismatches. A wider universe can be useful for discovery, but
it must not be described as a pure operating-peer set.

## Market-data contract

Fetch all selected securities through `market_quote_history` with one common,
widest window and period grain. Align by actual dates after retrieval. Declare
whether missing observations use inner intersection, explicit calendar alignment,
or another policy; never silently forward-fill returns.

For a current point-in-time conversion, use `market_fx_rates` and retain its
retrieval timestamp. Do not apply one current cross-rate to a historical return
series. Historical common-currency returns require a complete source-preserved
FX series; otherwise report local-currency returns or leave the comparison
unavailable.

## Structured analysis

Use `analysis_exec` with current-turn
`{name, selection, evidence_ref}` inputs. Choose `value`, `record`, or
`result` for the required evidence shape, then:

- compute simple or log returns from adjusted or unadjusted prices, as declared;
- produce Pearson and/or Spearman coefficients;
- report observation counts and coverage;
- calculate rolling correlations with a named window;
- examine lead-lag relationships as exploratory, not causal; and
- create a heatmap or clustering artifact when requested.

Read every series through `$VESTRY_DATA_DIR` and publish each coefficient or
diagnostic through `$VESTRY_RESULTS_PATH` with window, pair identity, precision, rounding,
and comparison scope. The runtime binds the complete inherited data manifest and execution receipt.

A peer universe that is too sparse, stale, or inconsistently aligned should
produce partial or unavailable results rather than padded comparisons.
