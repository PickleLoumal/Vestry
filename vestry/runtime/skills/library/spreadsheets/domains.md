# Domain-specific requirements

Apply guidance by the task, not the employer's industry. A clinic's cash forecast
uses finance conventions; its patient table uses clinical conventions. User/template
requirements govern. Read-only analysis reports gaps without changing source data.

## Finance

Keep scope, accounting basis, fiscal periods, actual/forecast status, currency,
scale and sign conventions consistent. Revenue differs from cash collection;
expense differs from payment; capex differs from depreciation. Preserve original
schedule drivers and accounting controls. Do not invent FX conversions or plugs.
Keep headcount, FTE and paid FTE distinct. Model costs using supported dates,
rates, units and timing. Reconcile debt principal/interest, working capital,
retained earnings, cash flow and ending balance-sheet cash where applicable.

Use dated editable assumptions and preserve actual periods. Refresh on business
and date keys without overlap; never advance labels over stationary inputs.
Compare matching periods, populations and basis. Show amount and percentage
variance with an explicit favorable/unfavorable meaning. Zero or missing bases
make a ratio unavailable, not zero. Label one-time adjustments separately.

Use the requested valuation method/date. For a DCF, expose operating drivers,
taxes, D&A, capex, working capital, cash flows, discount timing, terminal method
and enterprise-to-equity bridge. Verify IRR/XIRR signs and dates; never silently
substitute a different return. Sensitivities need genuine recomputation and a
stated difference from native Excel What-If data tables.

In working calculations, distinguish numeric inputs (blue), same-sheet formulas
(black), other-sheet links (green) and external links (red); output figures can
use neutral dark text. Use parenthesized negatives, appropriate percentage and
per-share precision, and date-based period headers. Keep fractional quantities
and raw precision. Reconciliation differences show two decimals and an explicit
unit-appropriate tolerance; missing checks are not PASS.

## Healthcare

Preserve raw patient/encounter records, identifiers, code definitions, protocols,
measurement units and denominators. Separate proposed corrections from originals.
Use only source-defined clinical thresholds and severity meanings, with context;
never invent medical advice. Keep printed identifiers and urgent-use fields
readable. Document completeness and critical calculation checks and distinguish
source/protocol verification from spreadsheet consistency checks.

## Marketing

Preserve campaign/channel grain, attribution window, funnel definitions, extracts'
freshness, spend currency and denominators. Document cleaning, exclusions and
category mappings without overwriting the raw export. Use targets only when supplied
and show their better/worse direction. Keep dates typed and source platform/as-of
notes near inputs. A chart should answer the requested comparison, not create a
redundant dashboard.

## Scientific research

Keep raw measurements intact: one observation per row, one variable/type per
column, units in headers and no merged analytical headers. Put transformations
in identifiable derived areas. Record protocols, exclusions, missingness and
reproducible random seeds/methods when applicable. Encode flags as values, not
color alone. Distinguish measured observations, simulations and assumptions.
Cross-check consequential calculations and preserve the requested study design.
