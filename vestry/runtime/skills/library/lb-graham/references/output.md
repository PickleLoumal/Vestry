# Graham value analysis output

Use the user's language consistently. The report should contain:

1. Scope: issuer, security, as-of date, currency, and financial periods.
2. Source reconciliation: statement dates, units, restatements, diluted shares,
   and any mismatch that limits comparison. Halt a requested screen if the key
   statements cannot be reconciled.
3. Balance-sheet value: reported current assets, liabilities, debt, user-approved
   haircut assumptions, and NCAV or liquidation range calculated in
   `analysis_exec`.
4. Earnings and coverage: multi-period profitability, cash conversion, leverage,
   dividends, and stability using like-for-like definitions.
5. Price comparison: dated canonical price, valuation ratios, and explicit margin-
   of-safety ranges. A low multiple is not itself a conclusion.
6. Value-trap evidence: shrinking assets, negative operating cash flow, receivable
   quality, dilution, insider/ownership changes, industry deterioration, and
   missing catalysts.
7. Conditional conclusion: what is cheap, why it may be cheap, material unknowns,
   and evidence that would change the view.
8. Evidence appendix: field, value, unit/currency, period, source title/URL,
   access date, and reported-versus-derived status.

Use `market_quote_history` for prices and `web_search` for filings and current
public context. All haircuts, ratios, trends, and scenario bands are produced in
structured `analysis_exec` from current evidence refs. This is analysis, not a
trade recommendation.
