# Company tear-sheet method

## Scope and required inputs

Define company and legal entity, public security and share class when relevant,
as-of date, reporting currency, audience, decision purpose, and requested
artifact. Build one canonical source set for identity, ownership, business and
segments, geography, customers/partners where disclosed, historical financials,
capital structure, public market data, external expectations, transactions,
and material developments. Each field retains source, date, period, unit,
currency, and reported, estimated, assumed, or derived status.

Read the one audience method that matches the request:
`references/equity-research.md`, `references/ib-ma.md`,
`references/corp-dev.md`, or `references/sales-bd.md`.

## Canonical domain definitions

- A tear sheet is a compact decision view, not a generic company encyclopedia.
- The same canonical fact and calculation must have the same value across every
  audience version; only selection and interpretation change.
- Public market facts, issuer-reported financials, dated external expectations,
  relationship disclosures, transaction facts, and analyst hypotheses are
  distinct evidence classes.
- LTM and NTM, reported and adjusted, enterprise and equity metrics, and actual
  and forecast periods remain explicit.
- Strategic fit, conversation starters, likely priorities, and transaction
  implications are analysis, not facts about the company.

## Ordered analysis workflow

1. Resolve company, entity, security, fiscal calendar, audience, and cutoff.
2. Collect the smallest complete source set for company profile, segments,
   financials, capital structure, price, transactions, relationships, and
   developments relevant to that audience.
3. Normalize periods, currency, units, shares, reported/adjusted definitions,
   and transaction states into one canonical fact table.
4. Calculate growth, margins, cash conversion, capitalization, enterprise value,
   multiples, segment mix, peer context, and returns once from that table.
5. Validate all arithmetic and repeated values before drafting narrative.
6. Select audience-specific facts and synthesize implications using the matching
   reference, while retaining explicit gaps and diligence questions.
7. Assemble a compact executive artifact and evidence appendix from the same
   canonical facts and calculations.

## Formulas and decision rules

- Growth: `(current / comparable) - 1` on like-for-like periods.
- Margins: compatible profit or cash flow divided by compatible revenue.
- `Net debt = debt and debt-like claims - cash`, with other EV adjustments shown
  separately.
- `Enterprise value = equity value + debt and senior claims + minority interest
  - cash - evidenced non-operating assets`.
- Enterprise multiples use pre-financing operating metrics; equity multiples
  use equity metrics. NTM values appear only when sourced.
- Segment mix uses consolidated revenue as denominator and explains
  intersegment eliminations when percentages do not sum to 100%.
- Subject and peer returns use common overlapping dates and adjustment basis.
- Transaction values retain equity/enterprise basis, consideration, announcement
  date, and status.

## Validation and reconciliation

Verify company/security identity, fiscal periods, units, currency, price date,
share basis, net debt, and every EV adjustment. Recompute growth, margins,
segment mix, multiples, and returns from raw observations. Tie segments to
consolidated totals or disclose eliminations; check percentage columns and table
totals; use one value wherever a fact repeats. Confirm relationships,
ownership, management facts, transactions, and external expectations have their
own current evidence. If source values conflict, disclose and resolve the
authoritative basis rather than silently selecting one.

## Scenario interpretation and limitations

Keep audience synthesis conditional: an acquisition fit is not transaction
probability, a conversation cue is not a known need, and an investment thesis
is not a reported fact. Private-company data, segment eliminations, sparse
forward estimates, undisclosed relationships, pending divestitures, and mixed
fiscal periods can limit a one-page comparison. Omit or label unavailable fields
instead of estimating them from training knowledge. Compactness does not justify
dropping dates, definitions, sources, or material risks.

## Evidence-bearing output requirements

Every version states company/entity, security when applicable, audience, as-of
date, reporting currency, and source cutoff. Include the audience's required
identity, business, financial, market or transaction context, synthesis, risks,
questions, and evidence appendix. Every factual field carries a dated source;
every derived metric identifies formula and inputs; every hypothesis is labeled
as analysis. The artifact and inline answer must agree exactly on all values.
