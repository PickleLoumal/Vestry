# SEC filing research method

## Scope and required inputs

Establish the legal issuer, ticker or CIK when available, security or entity
scope, requested fact or decision, form family, reporting period, and as-of
date. For each candidate filing retain form type, amendment status, accession
number or stable filing URL, filing date, covered period, source URL, and access
date. A calculation also needs the exact statement or note label, value, unit,
currency, scale, sign convention, and instant or duration dates for every input.

## Canonical domain definitions

- A **filing fact** is a value or statement reported in the filed document; a
  derived value is never relabeled as filed.
- Annual and interim statements describe fiscal periods, not assumed calendar
  periods. Balance-sheet facts are instants; income- and cash-flow facts are
  durations.
- Amendments are distinct filings. Restated values supersede earlier values
  only for the scope explicitly restated.
- GAAP or IFRS measures, management-defined non-GAAP measures, guidance, and
  outside expectations are different evidence classes and remain separate.
- Registration, announcement, effectiveness, pricing, and closing are distinct
  states. An ownership filing records disclosure, not motive or control by
  itself.

Use `reference/form-types.md` to choose the filing family and
`reference/objects.md` for the minimum evidence record.

## Ordered analysis workflow

1. Resolve the issuer and form family, then locate the exact primary filing.
2. Capture filing identity before extracting content; check for amendments and
   a later restatement covering the same period.
3. Isolate the smallest relevant statement, note, item, or ownership table.
   Prefer structured statement facts for arithmetic and use narrative text for
   definitions, contingencies, and management explanations.
4. Normalize taxonomy labels, periods, units, currency, scale, signs, and
   continuing-operations scope without erasing the reported label.
5. For comparisons, collect the same economic definition for every issuer or
   period and document any bridge needed to make the observations comparable.
6. Calculate only after the source set is complete; reconcile the result to
   filed totals or another independent statement relationship.
7. Write the conclusion with claim-level sources and explicit unavailable or
   incomparable fields. `reference/workflows.md` supplies specialized filing,
   peer, insider, ownership, and offering sequences.

## Formulas and decision rules

- Absolute change: `current - comparable`.
- Percentage change: `(current / comparable) - 1`, only when the base and sign
  make the percentage meaningful.
- Common-size margin: `compatible numerator / compatible revenue`.
- Per-share amount: `compatible earnings or cash flow / matching diluted-share
  basis`; do not mix basic and diluted shares.
- A multi-period trend uses like-for-like duration facts. Do not annualize an
  interim value unless the user requests it and the method is disclosed.
- When a taxonomy label changes, accept the bridge only if constituent facts
  reconcile to both reported totals; otherwise show the periods separately.

## Validation and reconciliation

- Confirm issuer, form, accession, filing date, fiscal period, amendment, unit,
  currency, scale, and instant/duration semantics.
- Tie statement subtotals to their components where the filing exposes them.
- Reconcile net income between the income and cash-flow statements, ending cash
  between cash flow and balance sheet, and diluted shares to the stated EPS
  basis when those fields are used.
- Verify comparison inputs use the same continuing-operations, segment,
  accounting, and restatement basis. Explain residual differences rather than
  forcing a zero.
- Recompute every published change, ratio, and table total from the preserved
  observations; division-by-zero or sign-changing bases remain not meaningful.

## Scenario interpretation and limitations

Filings are historical legal disclosures, not complete forecasts. Management
guidance is conditional and must not be blended into reported history. Do not
infer intent from insider transactions, completion from an offering
registration, or current legal requirements from a static reference. Sparse
XBRL, custom tags, acquisitions, discontinued operations, fiscal-calendar
changes, and foreign-issuer forms can make periods incomparable; narrow the
claim or expose a bridge rather than imputing a value.

## Evidence-bearing output requirements

State issuer, form, accession or stable URL, filed date, covered period, as-of
date, unit, currency, and amendment/restatement status. For every material
number identify the filed label and section, whether it is reported or derived,
and the exact formula and input observations when derived. Comparison tables
must preserve period and definition notes. Separate filing facts, management
claims, outside commentary, and analysis, and include an evidence appendix for
all material conclusions.
