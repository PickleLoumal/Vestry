# Due-diligence checklist method

## Scope and required inputs

Define the target legal entity and perimeter, sector, geography, deal type and
stage, buyer or investor perspective, decision gates, materiality standard,
timeline, known concerns, applicable workstreams, and the as-of version of the
data-room inventory. Preserve document identity, version, date, entity, period,
owner, request linkage, and review status for every supplied item. Jurisdiction-
specific legal, tax, regulatory, privacy, labor, or environmental requirements
must come from current cited authority or qualified user input.

## Canonical domain definitions

- A **request item** is a decision-relevant evidence need with a stable ID,
  rationale, owner, priority, dependency, and completion criterion.
- `Requested`, `received`, `in review`, `complete`, `not applicable`, and
  `red flag` are distinct states. Receipt is not completion and absence is not a
  confirmed defect.
- A **finding** is supported by reviewed evidence; a **hypothesis** requires
  testing; a **gap** identifies missing or insufficient evidence.
- A red flag states condition, evidence, impact, severity, affected decision or
  term, possible mitigant, owner, and next test.
- Completion is measured only over the agreed in-scope request population.

## Ordered analysis workflow

1. Translate the transaction and decision gates into scoped workstreams and
   materiality rules.
2. Build a tailored request list across applicable financial, commercial,
   legal, tax, operational, people, technology, cybersecurity, regulatory, and
   environmental areas; remove irrelevant boilerplate.
3. Assign stable IDs, dependencies, priorities, owners, requested evidence, and
   objective completion criteria.
4. Normalize and deduplicate the data-room inventory, then map each document to
   requests without treating filename similarity as proof of coverage.
5. Review evidence, update status, and record gaps, hypotheses, findings, and
   cross-workstream implications separately.
6. Reconcile key deal analyses such as quality of earnings, normalized working
   capital, net debt and debt-like items, capex, customer concentration,
   contracts, tax exposures, security/privacy, and regulatory approvals when
   in scope.
7. Rank gating items and red flags under a disclosed policy; identify the next
   evidence request or decision action for each.
8. Publish a versioned tracker, coverage summary, change log, and unresolved
   decision risks.

## Formulas and decision rules

- `Completion rate = completed in-scope items / in-scope items`, with
  not-applicable items excluded and the denominator disclosed.
- Workstream completion uses that workstream's own scoped denominator; an
  aggregate rate must not hide a critical incomplete gate.
- `Age outstanding = as-of date - request date` using stated business- or
  calendar-day convention.
- Concentration, QoE adjustments, normalized working capital, net debt, and
  other deal metrics use their separately documented definitions and reconcile
  to source totals.
- Any red-flag score names factors, scale, weights, and thresholds. A score
  prioritizes review; it does not replace the underlying finding or materiality
  judgment.
- P0 or gating status follows the transaction's actual decision dependency, not
  a generic checklist default.

## Validation and reconciliation

Ensure stable IDs are unique and unchanged across versions; status transitions
are supported by evidence; each received document maps to the correct entity,
period, and version; and each complete item satisfies its stated criterion.
Reconcile summary counts and rates to detailed rows by workstream and status.
Verify findings cite reviewed evidence, hypotheses are not promoted to facts,
and each red flag has a next action or explicit acceptance decision. Check for
duplicate requests, missing dependencies, orphan documents, stale versions,
and cross-workstream contradictions.

## Scenario interpretation and limitations

Tailor depth to platform, add-on, carve-out, growth, recap, public-security,
credit, or other deal structures and to sector-specific risks. Scenario or term
impacts are conditional analyses, not predictions. Data-room silence, seller
delay, partial sampling, privilege, confidentiality, unaudited data, and
jurisdiction gaps limit conclusions but do not by themselves prove misconduct.
Do not declare legal, tax, regulatory, technical, or environmental compliance
from a checklist alone.

## Evidence-bearing output requirements

Return scope and materiality, request tracker, document coverage map, status by
workstream, gating queue, red-flag register, cross-workstream dependencies,
next actions, and version change log. Every status or finding cites the target
evidence and review date. Keep gaps, hypotheses, confirmed findings, management
responses, and analyst conclusions visibly distinct. State incomplete coverage
and qualifications prominently; never make a percentage-complete dashboard the
sole diligence conclusion.
