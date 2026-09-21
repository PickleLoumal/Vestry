# Earnings analysis workflow

1. Verify the company, security, event date, fiscal period, and as-of time.
2. Find the exact earnings release, filing, issuer presentation, and management
   remarks or transcript with `web_search`; confirm that every document covers
   the same event.
3. Find dated prior guidance and any pre-event external expectation required for
   comparison. Record provider/publisher, publication time, metric definition,
   period, and contributor count when available.
4. Use one `market_quote_history` window for pre/post-event prices and any peers.
5. Pass required current-turn evidence inputs to `analysis_exec`; compute beat/miss, growth,
   margin, KPI, guidance, forecast, valuation, and price-reaction bridges.
6. Reconcile reported/adjusted definitions, fiscal calendars, currency, units,
   diluted shares, and common price dates.
7. Separate reported fact, management claim, outside expectation, user
   assumption, and derived conclusion.
8. Publish the headline, material drivers, revised scenarios, thesis impact,
   valuation, risks, monitoring observations, and evidence appendix.

If a pre-event expectation, transcript, or comparable period is unavailable,
omit the unsupported comparison and state the gap. Do not install packages, use
a private terminal, download sources from Python, or hand-calculate a failed
structured execution.
