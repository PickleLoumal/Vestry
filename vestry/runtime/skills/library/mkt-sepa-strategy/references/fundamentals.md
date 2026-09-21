# SEPA fundamental checks

Fundamental checks complement price structure by describing reported business
growth and quality. They do not explain price causality by themselves.

## Evidence fields

Use `web_search` for issuer filings, regulator records, earnings releases, and
other dated identifiable sources. Capture:

- quarterly and annual diluted EPS with accounting basis;
- revenue and comparable-period revenue;
- gross, operating, or free-cash-flow margin as requested;
- share count and material buybacks or issuance;
- ownership observations when their source and report date are known; and
- company catalysts as dated events, not predictions.

Keep GAAP and non-GAAP values separate and align fiscal periods. A negative or
near-zero prior denominator requires an absolute difference or unavailable
growth percentage.

## Structured calculations

Use `analysis_exec` for:

```text
growth = (current - prior_comparable) / abs(prior_comparable)
margin = metric / revenue
margin_change_points = current_margin_percent - prior_margin_percent
acceleration = current_growth_percent - prior_growth_percent
```

Pass only current-turn `{name, selection, evidence_ref}` inputs, read them
through `$VESTRY_DATA_DIR`, and publish values with `$VESTRY_RESULTS_PATH`
including unit, currency, fiscal period, precision, rounding, and comparison
scope.

## Assessment

Report each dimension as pass, fail, or unavailable under explicitly stated
framework thresholds. Separate revenue growth, earnings growth, margin change,
and share-count effects. Do not label cost reduction, buybacks, or margin
expansion as unsustainable without source-backed company context. Ownership and
catalysts remain supporting observations, not automatic scores.
