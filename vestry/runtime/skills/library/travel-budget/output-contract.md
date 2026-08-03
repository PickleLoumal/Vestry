# Travel Output Contract

Use this contract for a full travel-finance answer. Adapt headings to the user's language, but keep the decision logic intact.

## Verdict

Start with one of:

- **Go**: the tested budget fits liquidity, runway, and recovery constraints.
- **Modify**: the trip is possible only with clear caps or changed assumptions.
- **Delay**: the trip breaks liquidity, creates uncontrolled debt, or has no natural recovery path.

The verdict must state the financial reason, not just a mood label.

## Decision scorecard

When `travel_budget_affordability_table` has been called, the decision
scorecard is the GenUI artifact returned by that tool. Place the returned
`answer_token` (shaped like `[artifact:<artifact_id>]`) exactly once in the
final answer where the table should appear, on its own line as a standalone
paragraph with a blank line before and after. Never embed it inside a
sentence, list item, or table. Do not recreate the same scenario rows as a
Markdown table.

Only write a compact prose fallback if the table tool was unavailable or
returned `missing_inputs`.

Rules:

- Every currency amount or duration from tools must use its exact canonical
  display value, with the entity/time/scenario/field scope needed to identify
  it in the same line or row.
- Qualitative and comparative conclusions must use exact current-turn citation
  aliases when their support is not fully expressed by visible evidence
  values.
- If a scenario lacks a computed recovery plan, write `uncomputed` and explain the missing input.
- Do not mix a canonical quantity with a rounded, recomputed, or placeholder
  rendering of the same metric.
- Do not output both a GenUI artifact table and a Markdown scenario table.

## Tested budget

For a safe budget or cap, include:

- **Recommended cap:** rendered from tested simulation evidence.
- **User-budget verdict:** whether the user's intended spend is below, within, or above the destination budget bands.
- **Cheaper version:** usually the `minimum` scenario when it preserves the trip's core purpose.
- **Do-not-book-above line:** the tested amount above which runway, debt, or recovery becomes unacceptable.

If a successful simulation does not establish a tolerable boundary, run at most
one additional candidate. On a non-retryable output/contract failure, do not
retry or ask the user to choose unsupported candidate bands. Use an exact
authoritative budget/scenario output as a clearly labeled planning cap when one
exists; otherwise state that a precise safe ceiling is unavailable.

## Destination assumptions

State what destination-cost assumptions are available and what is missing:

- Source types supplied by the user: booking prices, personal estimate, travel price data, cost-of-living data, official/local sources, or booking-specific sources.
- Confidence level and why, if known.
- Rough total budget bands supplied: `minimum`, `economy`, and `comfortable`.
- Missing pieces: budget bands, route, duration, party/payer scope, season, visa/insurance, taxes/fees.

If no budget bands, booking assumptions, or current search evidence are available, say: `Destination budget bands are incomplete, so I cannot judge whether the trip budget is enough yet.` Ask the user for rough destination cost assumptions instead of inventing fallback bands.

## Financial impact

Connect trip spend to the user's financial posture:

- Liquidity after trip.
- Runway or cashflow impact.
- Concentration of spend relative to normal expenses or liquid assets.
- Whether debt is created and what APR-sensitive assumptions are missing.
- Which single assumption drives the risk most.

## Recovery plan

Recovery must be concrete:

- Recovery target: cash buffer, runway, debt payoff, or pre-trip liquid assets.
- Monthly recovery capacity.
- Recovery months.
- Required behavior: spending cut, added income, postponement, debt payoff order, or cheaper scenario.

Never write vague recovery language such as “several months” unless the tool did not have enough data; in that case label it uncomputed.

## Action plan

End with execution rules the user can follow:

1. Book only if the total expected spend stays inside the recommended tested scenario.
2. If the user budget is below the destination minimum, raise the budget, shorten the trip, or choose a cheaper destination before booking.
3. Use minimum viable trip levers: shorter stay, cheaper fixed costs, fewer paid activities, cheaper season, cheaper city, public transit.
4. Pre-commit the post-trip recovery rule before booking.
5. Stop or delay booking if a missing price pushes the scenario beyond the do-not-book line.

## Good answer standard

A good answer lets the user decide today. It says what to do, what not to book, what to cut first, how long recovery takes, and what evidence is missing.
