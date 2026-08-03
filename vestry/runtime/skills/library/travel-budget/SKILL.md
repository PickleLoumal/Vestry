---
name: travel-budget
display_name: Travel budget & affordability
version: "8"
priority: 80
enabled_by_default: true
description: "Provides travel financial advice using user-supplied destination cost assumptions, trip budget scenarios, affordability checks, FX, runway impact, recovery planning, and inline evidence attribution. Use when the user asks about travel planning, vacation affordability, destination budgets, safe trip budgets, travel debt, post-trip recovery, or trip-related income/cashflow assumptions."
when_to_use: "Travel planning, travel cost, vacation affordability, destination budget assumptions, safe trip budget, post-trip recovery, travel debt, FX, or explicit multi-month income assumptions for a trip."
allowed_tools:
  - ask_user_question
  - travel_budget_builder
  - travel_scenario_compare
  - travel_budget_affordability_table
  - travel_recovery_plan
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_budget_diagnostics
  - quant_simulate_spending
  - cashflow_project_runway
  - cashflow_bankruptcy_prob
  - quant_deep_scan
  - market_fx_rates
context: inline
---

# Travel budget & affordability

Travel financial advisor protocol for rough destination budgets, user-budget fit, affordability, runway impact, debt risk, and post-trip recovery. This is **not** a general travel planner: destination cost assumptions exist only to estimate whether the user's intended travel spend is enough and what it does to their finances. The skill follows the Claude Code skill layout: keep this `SKILL.md` as the entrypoint and read companion files from the base directory when a full recommendation needs more detail.

## When to use this skill

Apply when the user discusses **travel spending**, **whether a trip fits their finances**, **a destination budget**, **runway after travel**, **recovery after travel**, **FX across currencies**, **vacation scenario planning**, or supplies **explicit future income/expense assumptions** for a trip window.

Do **not** apply this skill to an ordinary weekly/category spending cap merely
because the user is temporarily in another city. If the user identifies the
place as home / visiting family and the question is only about normal categories
such as social spending or local transport, exit this protocol and use the
ordinary budget plan/execution tools.

You may answer in the user’s language (e.g. Chinese); **tool-backed claims**
still follow the always-loaded Evidence authoring contract: write exact
canonical display values with their scenario scope, and use only exact
current-turn citation aliases for qualitative or comparative support.

---

## Companion files

Use the files in this skill's base directory as progressive disclosure:

- `workflow.md` — Mandatory workflow, intake, destination assumptions, budget construction, recovery planning, and routing rules.
- `output-contract.md` — Detailed Output contract, decision template, scenario table rules, and concrete action-plan requirements.
- `validation-checklist.md` — Validation checklist, anti-patterns, and answer quality gate before final response.
- `evidence.md` — Qualitative tourism-spending evidence and references. Use it only for framing, not for inventing numeric costs.

For a full travel-finance recommendation, read `workflow.md`, `output-contract.md`, and `validation-checklist.md` before answering. Use `evidence.md` only when behavioral caveats matter.

---

## Skill comorbidity

1. Invoke **`travel-budget`** (this file) before domain tools for this topic, and follow the system's inline attribution contract for tool-backed quantities or factual claims; attribution does not require a separate skill call.
2. Optional: if the user wants explicit step-by-step reasoning visible, **`chain-of-thought`** may be loaded — **user-visible tool quantities and claims** still obey the inline attribution contract.

---

## Mandatory workflow summary

For user-facing travel financial advice, follow this chain unless the user explicitly limits scope:

0. **Intake gate (hard stop):** first classify the request. For **evaluate-my-budget** requests, a user-provided budget/range is required. For **recommend-a-budget** requests, the budget is the requested output—never ask the user to supply the answer. Instead require destination, rough duration, currency, party/payer scope, and prepaid/remaining-to-pay status, then derive one evidence-grounded candidate from destination assumptions or authoritative budget evidence. Ask only for genuinely missing blocking assumptions, before other domain tools.
1. **Clarify** blocking assumptions with `ask_user_question` or a short prose question. Do not ask what is already stated.
2. **Establish rough destination budget bands** from user-provided booking prices, intended budget, rough `minimum`, `economy`, and `comfortable` assumptions, or available native web-search evidence when current destination prices are needed.
3. **Stop on missing bands:** if no user-provided budget bands or booking assumptions exist, do not complete the recommendation. Ask the user to provide destination cost assumptions or a rough minimum/economy/comfortable budget.
4. **Build candidate budgets** with searchable `travel_budget_builder` (`tool_search` exact name → `use_tool` with the returned versioned `tool_ref`). In evaluate-my-budget mode include the user's original budget plus destination scenarios. In recommend-a-budget mode start with one destination-realistic candidate and expand only when comparison is requested or the first result does not establish a boundary.
5. **Check posture** with direct `quant_get_balance` / `quant_get_cashflow`, or searchable `quant_deep_scan` via `tool_search` → `use_tool`, when affordability is being judged.
6. **Simulate impact** with searchable `quant_simulate_spending` (`tool_search` exact name → `use_tool` with e.g. `quant_simulate_spending@1`; never pass the bare name as `tool_ref`) for the user budget and each destination scenario that will be recommended or compared.
7. **Build the inline comparison table** with searchable `travel_budget_affordability_table` after you have the user budget, destination minimum/economy/comfortable totals, liquid assets, and recovery capacity. Pass only the fixed four scenario totals and a short per-row verdict; the backend fills all numeric impact columns and returns an `answer_token` such as `[artifact:...]`. Put that token exactly once in the final answer where the GenUI table belongs, on its own line as a standalone paragraph. Do not write a Markdown comparison table yourself.
8. **Compare/recover** with searchable `travel_scenario_compare` and `travel_recovery_plan` when you need recommendation eligibility, cash-buffer restoration, or debt payoff details beyond the table.
9. **Answer** with a short intro, the single inline table artifact token from `travel_budget_affordability_table`, then analysis of whether the user's budget is enough, which scenario to choose, asset/runway impact, recovery path, and next actions.

If rough total budget bands are missing and cannot be supported by available evidence, disclose that the destination-cost layer is unverified and ask for cost assumptions instead of inventing fallback budgets.

If you cannot complete a step because data is missing, state the gap and give the next best action. Do not silently skip the step and still present a complete recommendation. See `workflow.md` for the full protocol.

---

## Advisor quality bar

Do not answer with only a risk label. A useful travel financial advisor must help the user make a decision and execute it.

Every full answer should include:

- **Go / modify / delay** recommendation, not just “high risk.”
- **User-budget verdict**: whether the user's stated budget is under, within, or above destination reality.
- **Budget cap** or tested candidate spend, rendered from tool evidence when available.
- **Minimum viable budget scenario** if the user is likely to go anyway: the `minimum` destination band, lower duration, lower fixed-cost cap, or a booking cap stated from the chosen candidate's canonical display value.
- **Recovery path**: what to cut, how much monthly recovery capacity exists, and when the user returns to the target buffer/runway.
- **Destination-cost integrity**: if no booking prices or user assumptions were provided, say that the destination cost layer is unverified.
- **Attribution integrity**: every ledger/tool quantity is the exact canonical
  display value with identifying scope beside it; no invented or cross-turn
  aliases; qualitative/comparative claims cite their necessary evidence; no
  redundant or conflicting evidence edges.

Forbidden weak answers:

- “High risk, postpone” with no cheaper alternative.
- Listing ledger facts without a travel budget.
- Giving travel-cost claims without booking prices or user-provided cost assumptions.
- Saying “recovery takes multiple months” without `travel_recovery_plan` or a clear missing-data caveat.
- Mixing a canonical quantity with a rounded, recomputed, or placeholder
  rendering of the same metric.

---

## Clarifying with `ask_user_question`

You **may** call **`ask_user_question`** under this skill when a blocking ambiguity has a **small, finite** answer set. Align with the global tool contract:

- **Order is mandatory:** if clarification is needed, call `ask_user_question` immediately after the required `Skill` calls and before all other domain tools. A later clarification after quant/market/search tools is invalid because facts will attach to the wrong turn.
- **One question = one decision** — never combine “duration + currency” or “prepaid vs variable + party size” in a single `question` string; use separate entries in `questions` (max **4** per call) or a second tool turn.
- Each item needs **`header`** (short chip), **`question`** (ends with `?`; unique string; used as answer key), and **`options`**: **2–4** objects with **`label`** + **`description`**. Do **not** add an “Other” option; the UI exposes custom input.
- **`multiSelect`**: only when several answers are genuinely valid (e.g. multiple trip cost components to stress-test). Default **false**.
- Put the **recommended** choice **first**; append **`(Recommended)`** to its **label** when you have a justified default.
- After answers return, **continue** the workflow (posture tools → scenario tools) using the resolved assumptions; still obey the inline attribution contract for all tool-backed quantities and claims.

**Travel-specific patterns (examples — adapt labels to the user’s language):**

| Blocking gap | Example `header` / `question` shape |
|--------------|-------------------------------------|
| Prepaid vs mostly on-trip spend | Header `Trip costs` — question like “Have major costs (flights/hotels) already been paid from the ledger account you care about?” Options: prepaid vs pay-as-you-go vs mixed. |
| FX relevance | Header `Currency` — “Should we convert trip estimates using live FX against your ledger currency?” Options: yes (quote trip currency) / ledger currency only / unsure (assume ledger). |
| Scenario type | Header `Goal` — “What do you want this analysis to optimize for?” Options: affordability vs runway vs one-off shock vs stress test. |
| Duration band (when exact days unknown) | Header `Duration` — “Roughly how long is the trip?” Options: weekend / ~1 week / 2+ weeks / other (custom). |

If the user already stated the fact clearly, **do not** ask again.

---

## Tool routing

**Searchable protocol (hard):** Tools listed as searchable below are not native function calls. Resolve each by exact name with `tool_search`, then invoke through `use_tool` using the returned **versioned** `tool_ref` (must include `@version`). Never pass a bare logical name as `use_tool.tool_ref`.

1. **Destination assumptions first:** use the user's budget, booking prices, user-provided `minimum`, `economy`, and `comfortable` bands, or native web-search evidence when needed.
2. **Budget scenarios (searchable):** **`travel_budget_builder`** for the user budget plus destination `minimum` / `economy` / `comfortable` assumptions; **`travel_scenario_compare`** when ranking options against recovery or liquidity thresholds.
3. **Posture (direct):** **`quant_get_balance`** / **`quant_get_cashflow`** when current liquidity, burn, or recent cashflow context is needed before scenarios.
4. **Explicit future assumptions (searchable):** prefer **`cashflow_project_runway`** (and related cashflow tools) so overrides enter the **deterministic** path. Use **`quant_simulate_spending`** for **one-off** spend shocks when the user is **not** supplying a full scenario vector — do **not** treat simulation as a substitute for a declared multi-month path.
5. **Recovery (searchable):** **`travel_recovery_plan`** for post-trip cash-buffer restoration or debt payoff timeline.
6. **Deep context (searchable, optional):** **`quant_deep_scan`** when a fuller balance-sheet / cashflow picture is warranted and allowed.
7. **FX (searchable):** **`market_fx_rates`** when trip or quotes differ from ledger currency.
8. **Stress / ruin-style analytics (searchable; only if relevant and user asks):** **`cashflow_bankruptcy_prob`** — interpret strictly per tool definitions; do not anthropomorphize.

Also searchable when needed: `quant_get_budget_diagnostics`, `travel_budget_affordability_table`. Same `tool_search` → `use_tool` contract; do not assume their schemas are directly exposed.

---

## Concrete budget number rule

When the user asks for a **single recommended budget figure** (e.g. "给我一个具体的安全预算数字", "what's a safe budget", "推荐多少"), you **MUST bind the recommendation to tool-produced evidence** rather than asserting a number you "feel" is safe. Do not retreat to qualitative language to avoid attribution rules — instead, **make the number a tool output**.

**Required iterative protocol:**

1. **Posture first.** Ensure you have current `Liquid Assets`, `Runway`, `avg_monthly_expense`, `avg_monthly_income` from `quant_get_balance` / `quant_get_cashflow` / `quant_deep_scan` (whichever already ran in this turn — do not re-call needlessly).
2. **Pick one starting candidate** in the trip's currency from destination bands,
   booking assumptions, the user's requested travel style, or authoritative
   budget/category headroom. Do not scale total monthly expenses into a short
   trip or category cap when fixed and unrelated expenses are outside scope.
   Convert with `market_fx_rates` only when currencies differ.
3. **Invoke searchable `quant_simulate_spending`** — first `tool_search` with `exact: "quant_simulate_spending"`, then `use_tool` with the returned versioned `tool_ref`. Its `arguments` must supply the candidate's exact numeric amount as `expense_amount` and exact currency code as `expense_currency` — for the user's original budget and each destination `minimum` / `economy` / `comfortable` candidate that will be compared. Each invocation yields distinct evidence for `Proposed Spend` (the candidate itself), `Emergency Coverage (Post-Spend)`, `Net-Burn Runway (Post-Spend)`, `Recovery Months To Restore Spend`, `Concentration Ratio`, and its risk assessment. **Each candidate produces its own evidence items and current-turn refs.** Never reuse a ref from another candidate merely because the displayed value looks similar. Never pass bare `quant_simulate_spending` as `use_tool.tool_ref`.
4. **Pick the recommended number** as the smallest destination-realistic scenario that also fits the user's tolerated financial band. Default: `Emergency Coverage (Post-Spend) ≥ 3 months`, `Net-Burn Runway (Post-Spend)` is not rapidly depleting, and `recommendation` is not "紧急" / "高风险". If the user's stated budget is below the destination `minimum`, say it is not enough before discussing affordability. If all realistic candidates land in `High risk`, recommend delay or a cheaper destination.
5. **Render the recommendation** with the exact `Proposed Spend` canonical
   display value returned by the chosen simulation call, with the chosen
   scenario identified in the same line. Do **not** restate, round, or
   recompute it. Cite additional evidence when the recommendation's reasoning
   is not fully expressed by the visible values.
6. **When listing alternative candidates as a comparison**, you **MUST** use
   each candidate's matching canonical display values for proposed spend,
   post-spend emergency coverage, and net-burn runway, with the candidate
   scope in the same row. Use exact current-turn citation aliases for a
   comparative verdict that depends jointly on several scenario outputs.
   Never write an unscoped duration figure.

**Honesty rule:** A "safe budget ceiling" is **only** valid if it is the
canonical `Proposed Spend` evidence value from a `quant_simulate_spending` call
you actually ran in this synthesis turn. Never invent, round, or recompute a
ceiling. If a successful result does not establish the boundary, run at most one
more candidate. If the tool returns a non-retryable output/contract failure, do
not retry it or ask the user to select among unsupported model-created bands.
Use successful budget/scenario evidence for a clearly labeled planning cap when
available; otherwise say that a precise safe ceiling could not be validated and
answer qualitatively from the remaining evidence.

---

## Answer shape

1. **Conclusion first** — affordable / cautious / high risk — in plain language (no internal profile slugs).
2. **Assumptions** — bullet list of calendar, party, currency, and scenario inputs.
3. **Destination cost evidence** — rough `minimum` / `economy` /
   `comfortable` budget bands, confidence, sources, and missing gaps; render
   exact canonical tool values with their scenario scope and cite qualitative
   claims with exact current-turn evidence refs when evidence is emitted.
4. **Scenario comparison** — user budget plus destination `minimum` / `economy` / `comfortable`; render budgets and post-spend evidence, and cite the comparison claim's joint support.
5. **Financial impact** — liquidity, runway, spend concentration, and threshold breaches.
6. **Recovery plan** — months to restore buffer/runway and debt payoff timeline when relevant.
7. **Concrete actions** — lower hotel tier, shift dates, reduce activities, use public transit, postpone, set a cash cap, or choose a cheaper destination.
8. **Caveats** — FX drift, incomplete bookings, psychological overspend risk, recall bias in user estimates (qualitative; no numbers unless from tools).
9. If tools cannot support a precise cap, **state the gap** and offer **next step**: e.g. **`ask_user_question`** for a finite branch, a short free-form ask for a number/date, or a second tool pass once assumptions are known.

For the detailed Output contract, read `output-contract.md`. For the Validation checklist, read `validation-checklist.md`. Do not complete the answer as a “full recommendation” unless it contains a tested budget, a posture impact, and a recovery path, or explicitly says which missing input/tool failure prevents that.

---

## Limitations

- Literature informs **bias and structure**, not **your** user’s trip price level — **do not** cite papers as proof of a specific budget number.
- Web travel estimates inform destination context, not the user’s affordability — always combine them with ledger posture or explicit user assumptions.
- **`quant_simulate_spending`** and runway tools encode **model assumptions**; distinguish **model output** from **household accounting truth**.
- Do not substitute **generic emergency-fund heuristics** from the web for **this user** without tool-backed posture.
