# Sum-of-the-parts valuation reference

SOTP values materially different business segments separately, then reconciles
the resulting enterprise values to parent equity value. Use it only when segment
disclosure is sufficient and the operating boundaries are economically
meaningful.

## Evidence inputs

Use `web_search` for:

- filed segment revenue, profit measure, assets, and reconciliation tables;
- inter-segment eliminations and unallocated corporate costs;
- debt, cash, preferred equity, minority interests, pensions, taxes, and other
  corporate claims;
- diluted shares and ownership percentages; and
- dated pure-play peer facts for each segment.

Use `market_quote_history` for the parent's dated market-price comparison.
Do not use static peer lists or illustrative companies as current evidence.

## Method

1. Align segment metrics to one reporting period and accounting basis.
2. Select a defensible valuation method and cited peer set for each segment.
3. Apply each segment method without mixing enterprise and equity multiples.
4. Reconcile eliminations, shared costs, corporate assets and liabilities, taxes,
   and ownership claims.
5. Divide parent equity value by diluted shares.
6. Compare the result with a price observation from the same valuation date.

A common enterprise-multiple bridge is:

```text
segment_EV_i = normalized_segment_metric_i * peer_multiple_i
sum_segment_EV = sum(segment_EV_i)

parent_equity_value = sum_segment_EV
                      + cash
                      + non_operating_assets
                      - debt
                      - preferred_equity
                      - minority_interest
                      - pension_or_other_claims
                      - capitalized_corporate_costs
                      - transaction_or_tax_leakage

SOTP_value_per_share = parent_equity_value / diluted_shares
market_gap_percent =
    (SOTP_value_per_share - market_price) / SOTP_value_per_share * 100
```

Operational coupling, shared intellectual property, tax leakage, or uncertain
cost allocation is an explicit scenario assumption, not a hidden haircut.

## Structured execution

Resolve source reads through exact `tool_search` and `use_tool`. Pass only
needed current-turn `{name, selection, evidence_ref}` inputs. Choose `value`
for one canonical quantity or literal, `record` for its complete evidence row,
or `result` for the full immutable tool result. Run them through
`analysis_exec` and read
them with `$VESTRY_DATA_DIR`, and validate period, unit, currency, ownership, and
enterprise/equity identity. Use `market_fx_rates` only for a current
point-in-time currency conversion; historical normalization requires a
source-preserved observation for that date. Publish each segment value,
reconciliation component, parent
equity value, per-share value, and market comparison through `$VESTRY_RESULTS_PATH` with
currency, precision, rounding, segment, fact period, and scenario scope. The
call declares only immutable inputs not already present in the workspace, while the runtime
binds every result to the complete inherited data manifest and execution receipt.

## Review gates

- Segment reporting is sufficiently granular and reconciles to consolidated
  statements.
- Peers are sourced and economically comparable.
- Eliminations and unallocated costs are not counted twice.
- Parent ownership and minority interests are explicit.
- Tax, separation, and dis-synergy assumptions are scenario ranges.
- A valuation gap is not treated as a catalyst, timing forecast, or trade
  recommendation.
