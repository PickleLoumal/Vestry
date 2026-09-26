# Post-earnings analysis method

## Scope and required inputs

Establish the issuer and security, reported fiscal period, event and publication
times, as-of cutoff, reporting currency, and the exact pre-event comparison
baseline. Required materials are the earnings release, filed report, investor
presentation or supplement, management remarks or transcript, prior guidance,
and any pre-event expectation the user wants tested. Preserve publisher,
publication time, contributor count when available, covered period, accounting
definition, unit, currency, and source for each expectation.

Read `references/workflow.md`, `references/report-structure.md`, and
`references/best-practices.md` before completing a post-event analysis or
artifact.

## Canonical domain definitions

- A beat or miss compares the reported result with an expectation published
  before the event for the same metric, period, currency, and accounting basis.
- Reported GAAP/IFRS, issuer-adjusted, management-defined KPI, guidance, and
  outside expectation are distinct series.
- Guidance may be a point, range, floor, ceiling, growth rate, or qualitative
  condition. A midpoint is a derived convenience, not management's point
  forecast.
- A forecast revision separates the old estimate, new evidence, changed driver,
  and new estimate.
- Price reaction describes an aligned market observation. It does not establish
  that earnings caused the move without supporting event evidence.

## Ordered analysis workflow

1. Verify that all source documents cover the same issuer, event, and fiscal
   period and record their publication sequence.
2. Build a source matrix for reported results, comparable prior periods, prior
   guidance, and pre-event expectations.
3. Normalize GAAP/adjusted definitions, fiscal calendars, currency, units,
   share basis, and one-time items.
4. Calculate beat/miss, year-over-year and sequential changes, margins, segment
   and KPI bridges, cash conversion, and guidance changes.
5. Explain the operational drivers using the release, filing, and management
   remarks; distinguish management explanation from analyst inference.
6. Update operating forecasts through explicit driver bridges, then recalculate
   valuation and scenarios on the same basis.
7. Measure subject and relevant peer price reactions over one common adjusted
   window.
8. Revise thesis, catalysts, risks, and monitoring KPIs, including the evidence
   that would disconfirm the new interpretation.

## Formulas and decision rules

- Absolute beat/miss: `reported - expectation`.
- Percentage beat/miss: `(reported / expectation) - 1` only when the expectation
  base is meaningful; otherwise show the absolute difference.
- Growth: `(current / comparable) - 1` with like-for-like periods and scope.
- Margin: `compatible profit or cash flow / compatible revenue`.
- Guidance midpoint: `(low + high) / 2`; retain both endpoints and do not use a
  midpoint for a one-sided or qualitative guide.
- Forecast change: `new estimate - old estimate`, with the change decomposed
  into evidenced price, volume, mix, margin, tax, share, or other drivers.
- Price return: `(adjusted end price / adjusted start price) - 1` on common
  timestamps and corporate-action basis.

## Validation and reconciliation

Confirm expectation timestamps precede the event and definitions match the
reported metric. Tie revenue, profit, EPS, cash flow, segment totals, diluted
shares, and guidance arithmetic to primary sources. Recompute all differences,
rates, bridges, forecast changes, valuation outputs, and price returns. Verify
the same value appears wherever repeated and every chart equals its source
table. Quotes must be short, exact, attributed, and tied to the correct event.
Missing consensus, a missing transcript, or incomparable adjusted measures must
remain explicit gaps.

## Scenario interpretation and limitations

Base, upside, and downside cases update coherent operating and valuation
drivers; they are not retrospective labels for the reported quarter. Distinguish
one-time timing effects from changes in run rate and separate guidance wording
from quantified guidance. Consensus dispersion, contributor churn, after-hours
liquidity, simultaneous macro news, fiscal-calendar changes, acquisitions, and
non-GAAP definition changes can limit beat/miss or reaction comparisons. Avoid
causal claims and false precision when evidence cannot isolate the effect.

## Evidence-bearing output requirements

Lead with what changed and why it matters. Include the source timeline, reported
results versus comparable and expectation, driver bridge, guidance update,
forecast revisions, valuation impact, aligned price reaction, thesis changes,
catalysts, risks, monitoring observations, and evidence appendix. Every number
states period, definition, unit, currency, source, and reported or derived
status. Separate reported facts, management claims, outside expectations,
assumptions, and analysis throughout.
