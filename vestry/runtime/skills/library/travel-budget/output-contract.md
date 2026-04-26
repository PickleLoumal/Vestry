# Travel Output Contract

Use this contract for a full travel-finance answer. Adapt headings to the user's language, but keep the decision logic intact.

## Verdict

Start with one of:

- **Go**: the tested budget fits liquidity, runway, and recovery constraints.
- **Modify**: the trip is possible only with clear caps or changed assumptions.
- **Delay**: the trip breaks liquidity, creates uncontrolled debt, or has no natural recovery path.

The verdict must state the financial reason, not just a mood label.

## Decision scorecard

Include a compact scorecard when the answer compares scenarios:

| Scenario | Trip budget | Post-trip posture | Recovery | Verdict |
|---|---:|---|---|---|
| Lean | `[ref:...]` | `[ref:...]` | `[ref:...]` | Go / Modify / Delay |
| Base | `[ref:...]` | `[ref:...]` | `[ref:...]` | Go / Modify / Delay |
| Comfort | `[ref:...]` | `[ref:...]` | `[ref:...]` | Go / Modify / Delay |

Rules:

- Every currency amount or months figure from tools must be cited with `[ref:...]`.
- If a scenario lacks a computed recovery plan, write `uncomputed` and explain the missing input.
- Do not mix raw numbers and citations for the same metric.

## Tested budget

For a safe budget or cap, include:

- **Recommended cap:** cited from a tested tool fact.
- **Cheaper version:** a lower scenario that preserves the trip's core purpose.
- **Do-not-book-above line:** the tested amount above which runway, debt, or recovery becomes unacceptable.

If the tool calls do not bracket a tolerable cap, say that clearly and either run another candidate or ask which risk band the user accepts.

## Destination evidence

State what the search found and what it did not find:

- Source types used: travel price data, cost-of-living data, official/local sources, booking-specific sources.
- Confidence level and why.
- Missing pieces: flights, lodging dates, route, season, activities, visa/insurance, taxes/fees.

If `travel_destination_cost_search` has **no sources**, say: `Destination research incomplete: no sources were found, so destination costs are unverified.` Do not substitute generic destination reputation for evidence.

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

1. Book only if fixed costs stay under the tested cap.
2. Keep a daily cash envelope for variable spend.
3. Use minimum viable trip levers: shorter stay, cheaper lodging, fewer paid activities, cheaper season, cheaper city, public transit.
4. Pre-commit the post-trip recovery rule before booking.
5. Stop or delay booking if a missing price pushes the scenario beyond the do-not-book line.

## Good answer standard

A good answer lets the user decide today. It says what to do, what not to book, what to cut first, how long recovery takes, and what evidence is missing.
