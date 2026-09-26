# Spreadsheet audit method

## Scope and required inputs

Set the audit boundary to a range, sheet, workbook, or named model output and
state whether the task is review-only or includes a separately produced repair
copy. A cell-level audit needs formulas, cached values, sheet names, named
ranges, dates, units, hidden rows/sheets, merged cells, calculation settings,
external-link metadata, and the relevant precedents and dependents. Model-level
work also needs the model type, actual/forecast boundary, sign convention,
scenario controls, and expected statement or valuation outputs.

## Canonical domain definitions

- A **confirmed defect** violates a formula, source, or model invariant on the
  evidenced workbook. A **warning** is a supported risk or inconsistency. An
  **untested area** lacks enough evidence; it is not a pass.
- A hardcode is problematic when it replaces a formula or undocumented input,
  not merely because a cell contains a number.
- A circular reference can be intentional only when its economic loop,
  iteration method, convergence rule, and breaker are explicit.
- Severity follows output impact: critical affects a relied-upon result;
  warning creates fragility or ambiguity; informational concerns readability or
  convention without changing results.

## Ordered analysis workflow

1. Map sheets, visible and hidden ranges, names, formulas, external links,
   inputs, outputs, and dependency flow without mutating the source.
2. Establish formula-pattern regions and the workbook's existing conventions.
3. Scan for calculation errors, broken references, pasted-over formulas,
   constants inside formulas, off-by-one ranges, inconsistent copied formulas,
   date and unit mismatches, and unintended circularity.
4. Trace material outputs backward through their full formula frontier and
   forward from key assumptions to expected outputs.
5. For integrated models, run the model-specific reconciliations and inspect
   DCF, LBO, merger, comps, or three-statement logic that is actually present.
6. Stress the evidenced model at meaningful edge cases without inventing
   assumptions or interpreting formatting as calculation behavior.
7. Produce findings in first-divergence order, then summarize downstream impact
   and untested scope. If repairs are requested, apply them only to a new copy
   and rerun the identical audit suite.

## Formulas and decision rules

- Formula-pattern checks compare normalized relative references within a
  region; a different formula is not an error when the row or period role
  changes.
- Range checks verify first and last intended members, subtotal exclusions, and
  whether hidden rows are intentionally included.
- Three-statement checks include `assets = liabilities + equity`, cash-flow
  ending cash = balance-sheet cash, roll-forwards, and statement/schedule ties.
- DCF checks include unlevered cash flow, discount timing, terminal-value
  discounting, WACC capital weights, enterprise-to-equity bridge, and diluted
  shares.
- LBO checks include sources and uses, debt tranches, cash sweep, PIK accrual,
  exit metric basis, fees, interim distributions, MOIC, and dated IRR.
- Merger checks include consideration, sources and uses, purchase accounting,
  synergies, foregone interest, post-deal shares, and accretion/dilution.
- Percentage and ratio checks are not meaningful when the denominator is zero
  or changes sign; report the underlying values instead.

## Validation and reconciliation

Recompute asserted checks from the evidenced formulas and values. Quantify every
balance, cash, schedule, and valuation break by period. Confirm actual and
forecast date headers align across sheets; currencies, scales, percentage
storage, and sign conventions are consistent; formula cells do not silently
become values; and cross-sheet links point to the intended period and account.
Verify intentional circular models converge under their documented settings.
The findings count must reconcile to the detailed table by severity and
category.

## Scenario interpretation and limitations

Test zero and negative growth, losses, negative EBITDA, net cash, leverage
paydown beyond zero, terminal assumptions near invalid bounds, and scenario
switches only when the model exposes those drivers. Heuristic reasonableness
flags are prompts for review, not defects without a company-specific basis.
Macros, external links, volatile functions, unsupported formulas, stale cached
values, protected content, and missing precedent ranges limit what can be
proven; identify the limitation instead of reconstructing the missing model.

## Evidence-bearing output requirements

Return model type and scope, overall status, and a findings table containing
sheet, cell or range, severity, category, observed formula/value, expected
invariant, quantified impact, evidence, and suggested repair. Group downstream
symptoms under the first owning defect where possible. Include checks executed,
checks not executable, calculation assumptions, and the source workbook
identity. Any corrected artifact must be a distinct copy with a change log and
the post-repair results of the same checks.
