# Travel Advisor Workflow

## Intake checklist

Before concluding, make implicit items explicit. Use `ask_user_question` for finite choices and a short prose follow-up for specific dates or numbers. Distinguish **evaluate-my-budget** from **recommend-a-budget**: only the former requires the user to supply an intended budget. In the latter, never ask the user for the number they asked the advisor to recommend.

- **Horizon:** trip dates or month, duration, party size, adults/children.
- **Destination and origin:** city/country, origin airport or city when transport pricing matters.
- **Travel style:** lean, base, comfort, splurge; lodging standard; cabin class.
- **Cash vs. booked:** prepaid flights/hotels versus variable destination spend.
- **Currency:** trip currency versus ledger currency; use `market_fx_rates` when different.
- **User budget anchor:** intended total spend or budget range for evaluate-my-budget requests; for recommend-a-budget requests, derive the initial candidate from destination or authoritative budget evidence.
- **Income path:** explicit future income/expense schedule; use deterministic cashflow tools.
- **Risk tolerance:** cash-only, paid-in-full card, willing to carry debt, target recovery time.
- **Priority:** maximize affordability, minimize recovery time, preserve comfort, or compare destinations.

## Destination cost policy

Use user-provided assumptions first. When current destination prices are needed and `web_search` is available, use its structured sources as evidence; do not require a dedicated destination-cost tool.

1. Use user-provided booking prices, stated trip budget, rough trip-level assumptions, or `web_search` evidence before recommending a destination budget.
2. The v1 target remains rough trip-level bands, not a detailed itinerary quote: `minimum`, `economy`, and `comfortable`.
3. If those bands are missing, stop and ask the user for destination cost assumptions or a rough minimum/economy/comfortable estimate.
4. Any external estimate supplied by the user should carry currency, assumptions, and confidence when known.
5. When only user-supplied assumptions exist, say destination costs are unverified and analyze those assumptions explicitly.

## Budget construction protocol

Use `travel_budget_builder` to turn user-provided assumptions into scenarios. Separate:

- **Fixed transport:** flights, trains, car rental base, long-distance transit.
- **Lodging:** nightly rate, taxes, resort fees, cleaning fees, parking.
- **Daily variable spend:** food, coffee/snacks, local transport, small purchases.
- **Activities:** admissions, tours, paid experiences, entertainment.
- **Pre-trip/compliance:** visa, insurance, vaccinations, SIM/eSIM, gear.
- **Hidden costs:** baggage, foreign transaction fees, ATM fees, tips, city taxes, airport transfers, change/cancellation fees.
- **Contingency:** normal buffer plus uncertainty buffer for weak data, peak season, or spontaneous spending.

For evaluate-my-budget requests, produce the user's budget scenario plus the destination `minimum`, `economy`, and `comfortable` scenarios. For recommend-a-budget requests, begin with one destination-realistic scenario and add alternatives only when needed to locate a boundary or when the user asks for comparison. Do not force fine-grained lodging/food/transport/activity breakdowns in v1; rough total budgets are enough for financial impact simulation.

## Scenario comparison

Use `travel_scenario_compare` when there is more than one budget path or when a single path needs to be checked against liquidity/recovery thresholds.

- Compare user budget, destination minimum, destination economy, and destination comfortable.
- State whether the user budget is below, within, or above the destination bands.
- Compare trip total, remaining-to-pay, cash buffer after trip, runway impact, debt created, and recovery months.
- Recommend the smallest destination-realistic scenario that fits the user's financial thresholds; if none fit, recommend delay or a cheaper destination.
- Identify the dominant constraint: insufficient user budget, destination cost, income timing, debt APR, or recovery capacity.

## Recovery plan protocol

A travel financial plan is incomplete until it answers: **how long until the user is financially normal again after the trip?**

Use `travel_recovery_plan` when you have enough posture data or user assumptions to estimate recovery:

- Target may be restoring pre-trip liquid assets, restoring a minimum cash buffer, or restoring pre-trip runway.
- If travel creates card debt, ask for APR or clearly state that APR-sensitive interest cannot be computed.
- Default debt payoff recommendation: highest-interest-first. Offer snowball only when motivation or multiple small debts matter.
- If monthly recovery capacity is zero or negative, say the trip has no natural recovery path without cutting spending, adding income, reducing the trip budget, changing destination, or delaying.

## Tool routing

Searchable tools below are not native calls: `tool_search` with the exact canonical name, then `use_tool` with the returned versioned `tool_ref` (must include `@version`). Never pass a bare logical name as `use_tool.tool_ref`.

1. Destination assumptions first: user budget, booking prices, user-provided rough total budget bands, or native web-search evidence.
2. Budget scenarios (searchable): `travel_budget_builder` for user budget + minimum/economy/comfortable.
3. Posture: direct `quant_get_balance` / `quant_get_cashflow`, or searchable `quant_deep_scan`.
4. Explicit future assumptions (searchable): `cashflow_project_runway`; use `quant_simulate_spending` for one-off spend shocks.
5. Scenario ranking (searchable): `travel_scenario_compare`.
6. Recovery (searchable): `travel_recovery_plan`.
7. FX (searchable): `market_fx_rates`.
8. Stress/ruin analytics (searchable): `cashflow_bankruptcy_prob` only when relevant and requested.
9. Affordability table (searchable): `travel_budget_affordability_table` for the inline GenUI comparison artifact.
