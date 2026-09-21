# SEC research workflows

## Filing and event review

1. Identify issuer, jurisdiction, form family, and requested as-of period.
2. Find the exact filing on SEC.gov or the issuer investor-relations site with
   `web_search`; prefer the filed document over an aggregator summary.
3. Record filing identity and isolate only the relevant statements, notes, or
   item sections.
4. Separate reported facts, management explanations, and outside commentary.
5. Cite each factual claim and state any unavailable or incomparable period.

## Multi-period or peer comparison

1. Collect the same line definition for each period or company.
2. Reconcile fiscal calendars, currency, units, continuing operations,
   restatements, and diluted share counts.
3. Pass the sourced observations as named evidence inputs to `analysis_exec`.
4. Calculate changes, margins, ratios, or tables in Python; mark intentional
   cross-entity or cross-period outputs with comparison scope.
5. Explain material definition differences instead of forcing a false match.

## Insider, ownership, or offering analysis

Capture reporting person/entity, relationship, transaction or report date,
security class, amount, price when disclosed, ownership form, amendment status,
and filing source. Do not infer intent from a filing alone. Offering analysis
must distinguish registration capacity, preliminary terms, and final terms.

No workflow installs a package, invokes a shell, or calls EDGAR from Python.
Public retrieval remains within `web_search`; calculations remain within
structured `analysis_exec`.
