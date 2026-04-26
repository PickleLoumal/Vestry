# Travel Advisor Workflow

## Intake checklist

Before concluding, make implicit items explicit. Use `ask_user_question` for finite choices and a short prose follow-up for specific dates or numbers.

- **Horizon:** trip dates or month, duration, party size, adults/children.
- **Destination and origin:** city/country, origin airport or city when transport pricing matters.
- **Travel style:** lean, base, comfort, splurge; lodging standard; cabin class.
- **Cash vs. booked:** prepaid flights/hotels versus variable destination spend.
- **Currency:** trip currency versus ledger currency; use `market_fx_rates` when different.
- **Income path:** explicit future income/expense schedule; use deterministic cashflow tools.
- **Risk tolerance:** cash-only, paid-in-full card, willing to carry debt, target recovery time.
- **Priority:** maximize affordability, minimize recovery time, preserve comfort, or compare destinations.

## Destination research policy

Always search when producing a travel plan or travel financial recommendation unless the user explicitly refuses browsing.

1. Use `travel_destination_cost_search` before recommending a destination budget.
2. Attempt at least two source types when possible: traveler-cost/travel-price data and city cost-of-living or official destination data.
3. If flights or hotels matter and no reliable price is supplied, do not invent fares or room rates. Research context, ask for route/date/cabin, or mark the estimate missing.
4. Every external estimate should carry source, retrieval context, currency/category, and confidence.
5. If browsing is refused, say destination costs are unverified and only analyze user-supplied assumptions.
6. If search returns **no sources**, empty estimates, or low confidence, say the destination research failed or is incomplete. Do not write destination-cost claims as researched facts.

## Budget construction protocol

Use `travel_budget_builder` to turn researched or user-provided assumptions into scenarios. Separate:

- **Fixed transport:** flights, trains, car rental base, long-distance transit.
- **Lodging:** nightly rate, taxes, resort fees, cleaning fees, parking.
- **Daily variable spend:** food, coffee/snacks, local transport, small purchases.
- **Activities:** admissions, tours, paid experiences, entertainment.
- **Pre-trip/compliance:** visa, insurance, vaccinations, SIM/eSIM, gear.
- **Hidden costs:** baggage, foreign transaction fees, ATM fees, tips, city taxes, airport transfers, change/cancellation fees.
- **Contingency:** normal buffer plus uncertainty buffer for weak data, peak season, or spontaneous spending.

Produce lean/base/comfort/splurge scenarios when the user asks for options. Do not force all four if the user asks for a single strict budget.

## Scenario comparison

Use `travel_scenario_compare` when there is more than one budget path or when a single path needs to be checked against liquidity/recovery thresholds.

- Compare trip total, remaining-to-pay, cash buffer after trip, runway impact, debt created, and recovery months.
- Recommend the largest scenario that fits the user's stated thresholds; if none fit, recommend the least damaging option and label the trip high risk.
- Identify the dominant constraint: lodging, flights, daily spend, income timing, debt APR, or recovery capacity.

## Recovery plan protocol

A travel financial plan is incomplete until it answers: **how long until the user is financially normal again after the trip?**

Use `travel_recovery_plan` when you have enough posture data or user assumptions to estimate recovery:

- Target may be restoring pre-trip liquid assets, restoring a minimum cash buffer, or restoring pre-trip runway.
- If travel creates card debt, ask for APR or clearly state that APR-sensitive interest cannot be computed.
- Default debt payoff recommendation: highest-interest-first. Offer snowball only when motivation or multiple small debts matter.
- If monthly recovery capacity is zero or negative, say the trip has no natural recovery path without cutting spending, adding income, reducing the trip budget, changing destination, or delaying.

## Tool routing

1. Destination first: `travel_destination_cost_search`.
2. Budget scenarios: `travel_budget_builder`.
3. Posture: `quant_get_balance`, `quant_get_cashflow`, or `quant_deep_scan`.
4. Explicit future assumptions: `cashflow_project_runway`; use `quant_simulate_spending` for one-off spend shocks.
5. Scenario ranking: `travel_scenario_compare`.
6. Recovery: `travel_recovery_plan`.
7. FX: `market_fx_rates`.
8. Stress/ruin analytics: `cashflow_bankruptcy_prob` only when relevant and requested.
