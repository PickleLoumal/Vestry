# Canonical market-data reference

| Need | Canonical route |
|---|---|
| Current quote or historical price window | `market_quote_history` |
| Current FX cross with retrieval timestamp | `market_fx_rates` |
| Current macro context bundle with explicit as-of | `market_macro_indicators` |
| Public company, fund, option, estimate, ownership, or news facts | `web_search` |
| Returns, covariance, volatility, drawdown, rolling statistics, or artifact | `analysis_exec` |

For every price series retain security/listing identity, timestamps and
timezone, adjusted basis, currency, grain, date window, corporate-action
treatment, source, retrieval time, availability, and current evidence ref.
Request the widest window once and derive shorter windows from it.

`market_fx_rates` is a current point-in-time read, not historical FX history.
Request one explicit pair with `base_currency` and `quote_currency`; the result
contains one directional `rate`, the provider's `rate_as_of` date, and the
`retrieved_at` timestamp. No all-currency scan or reciprocal table is generated.
When no rate is returned, retain the retrieval timestamp and `source_issues`.
A timeout is an unsuccessful attempt, not evidence of ongoing provider downtime;
refresh it before making a claim about present availability in a later turn.
Do not apply one current rate across a historical return window. Align
securities by actual trading dates and declare the missing-observation policy;
never silently forward-fill a return.

Pass only required current-turn `{name, selection, evidence_ref}` inputs to
`analysis_exec`, choosing `value`, `record`, or `result` for the required
evidence shape. Read selected JSON with `$VESTRY_DATA_DIR` and inspect
`anchor` for unit and scope. Declare price basis, return type, sampling
frequency, annualization, observation count, window, currency, and missing-data
policy. Publish each answerable output through `$VESTRY_RESULTS_PATH`; the runtime binds
the complete inherited data manifest and execution receipt explicitly.

Use aligned return series rather than price levels for covariance or
correlation. If a required observation is missing, report it unavailable rather
than inventing a ticker, price, date, corporate action, option field, estimate,
or source.
