---
name: travel-budget
display_name: Travel budget & affordability
version: "4"
priority: 80
enabled_by_default: true
description: "Provides travel financial advice using destination cost research, trip budget scenarios, affordability checks, FX, runway impact, recovery planning, and fact-citation. Use when the user asks about travel planning, vacation affordability, destination budgets, safe trip budgets, travel debt, post-trip recovery, or trip-related income/cashflow assumptions."
when_to_use: "Travel planning, travel cost, vacation affordability, destination budget research, safe trip budget, post-trip recovery, travel debt, FX, or explicit multi-month income assumptions for a trip."
allowed_tools:
  - ask_user_question
  - travel_budget_builder
  - travel_scenario_compare
  - travel_recovery_plan
  - quant_get_balance
  - quant_get_cashflow
  - quant_simulate_spending
  - cashflow_project_runway
  - cashflow_bankruptcy_prob
  - quant_deep_scan
  - market_fx_rates
context: inline
---

# Travel budget & affordability

Travel financial advisor protocol for destination research, trip budgets, affordability, runway impact, debt risk, and post-trip recovery. The skill follows the Claude Code skill layout: keep this `SKILL.md` as the entrypoint and read companion files from the base directory when a full recommendation needs more detail.

## When to use this skill

Apply when the user discusses **travel planning**, **destination choice**, **travel spending**, **whether a trip fits their finances**, **runway after travel**, **recovery after travel**, **FX across currencies**, **vacation scenario planning**, or supplies **explicit future income/expense assumptions** for a trip window.

You may answer in the user’s language (e.g. Chinese); **numeric claims from tools** still follow **fact-citation** (`[ref:…]` only).

---

## Companion files

Use the files in this skill's base directory as progressive disclosure:

- `workflow.md` — Mandatory workflow, intake, destination research, budget construction, recovery planning, and routing rules.
- `output-contract.md` — Detailed Output contract, decision template, scenario table rules, and concrete action-plan requirements.
- `validation-checklist.md` — Validation checklist, anti-patterns, and answer quality gate before final response.
- `evidence.md` — Qualitative tourism-spending evidence and references. Use it only for framing, not for inventing numeric costs.

For a full travel-finance recommendation, read `workflow.md`, `output-contract.md`, and `validation-checklist.md` before answering. Use `evidence.md` only when behavioral caveats matter.

---

## Skill comorbidity

1. If you will cite **any** numeric fact from quant/cashflow/market tools, load **`fact-citation`** via **`Skill`** first (global rule). Then invoke **`travel-budget`** (this file) before domain tools for this topic.
2. Optional: if the user wants explicit step-by-step reasoning visible, **`chain-of-thought`** may be loaded — **user-visible numbers** still obey fact-citation.

---

## Mandatory workflow summary

For user-facing travel financial advice, follow this chain unless the user explicitly limits scope:

0. **Intake gate (hard stop):** after loading `fact-citation` and `travel-budget`, inspect the user's request before any ledger, market, FX, provider-native browsing, budget, scenario, or recovery tool. If party size, prepaid status, travel style/scenario preference, currency handling, or trip-cost scope is missing and can be answered with finite choices, the **first non-`Skill` tool call must be `ask_user_question`**. Do not call `quant_get_balance`, `quant_get_cashflow`, `market_fx_rates`, `travel_budget_builder`, `travel_scenario_compare`, or `travel_recovery_plan`, and do not rely on provider-native browsing, until that clarification returns. If all blocking assumptions are already stated, proceed directly.
1. **Clarify** blocking assumptions with `ask_user_question` or a short prose question. Do not ask what is already stated.
2. **Research** destination costs with provider-native browsing when browsing is enabled for the current run. Do **not** call a `web_search` function/tool; native browsing is a provider capability, not a Vestry tool. If there are **no sources**, disclose that before giving advice.
3. **Build** at least one concrete budget with `travel_budget_builder`. If offering options, build lean/base/comfort/splurge or the requested subset.
4. **Check posture** with `quant_get_balance` and `quant_get_cashflow` or `quant_deep_scan` when affordability is being judged.
5. **Simulate impact** with `quant_simulate_spending` for each candidate budget that will be recommended or compared.
6. **Compare** options with `travel_scenario_compare` when multiple scenarios exist.
7. **Recover** with `travel_recovery_plan` whenever you mention post-trip recovery, cash-buffer restoration, or debt payoff.
8. **Answer** with a recommendation, a budget cap, trade-offs, recovery path, and next actions.

Always search when producing a travel plan or travel financial recommendation unless the user explicitly says not to browse. Use provider-native browsing for this research when it is enabled; do **not** call a `web_search` function/tool and do **not** call Scout-backed search tools. If native browsing is unavailable, blocked, or returns no usable sources, disclose that the destination cost layer is unverified before giving advice.

If you cannot complete a step because data is missing, state the gap and give the next best action. Do not silently skip the step and still present a complete recommendation. See `workflow.md` for the full protocol.

---

## Advisor quality bar

Do not answer with only a risk label. A useful travel financial advisor must help the user make a decision and execute it.

Every full answer should include:

- **Go / modify / delay** recommendation, not just “high risk.”
- **Budget cap** or tested candidate spend, cited from tool facts when available.
- **Minimum viable trip plan** if the user is likely to go anyway: shorter trip, one-city alternative, lodging cap, daily cap, free/low-cost activities, public transit, prepaid cutoff, or “do not book if above X” rule.
- **Recovery path**: what to cut, how much monthly recovery capacity exists, and when the user returns to the target buffer/runway.
- **Search integrity**: if no sources or no prices were found, say that the destination cost layer is unverified.
- **Citation integrity**: no raw ledger/tool numbers outside `[ref:...]`; no placeholder refs; no repeated or conflicting refs for the same claim.

Forbidden weak answers:

- “High risk, postpone” with no cheaper alternative.
- Listing ledger facts without a travel budget.
- Giving travel-cost claims after search returned no sources.
- Saying “recovery takes multiple months” without `travel_recovery_plan` or a clear missing-data caveat.
- Mixing raw numbers and `[ref:...]` in the same metric.

---

## Clarifying with `ask_user_question`

You **may** call **`ask_user_question`** under this skill when a blocking ambiguity has a **small, finite** answer set. Align with the global tool contract:

- **Order is mandatory:** if clarification is needed, call `ask_user_question` immediately after the required `Skill` calls and before all other domain tools. A later clarification after quant/market/search tools is invalid because facts will attach to the wrong turn.
- **One question = one decision** — never combine “duration + currency” or “prepaid vs variable + party size” in a single `question` string; use separate entries in `questions` (max **4** per call) or a second tool turn.
- Each item needs **`header`** (short chip), **`question`** (ends with `?`; unique string; used as answer key), and **`options`**: **2–4** objects with **`label`** + **`description`**. Do **not** add an “Other” option; the UI exposes custom input.
- **`multiSelect`**: only when several answers are genuinely valid (e.g. multiple trip cost components to stress-test). Default **false**.
- Put the **recommended** choice **first**; append **`(Recommended)`** to its **label** when you have a justified default.
- After answers return, **continue** the workflow (posture tools → scenario tools) using the resolved assumptions; still obey **fact-citation** for any tool numbers.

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

1. **Destination first:** provider-native browsing for travel plans and destination-specific budgets unless browsing is refused. Native browsing is not a callable Vestry function tool; never emit a `web_search` tool call.
2. **Budget scenarios:** **`travel_budget_builder`** for lean/base/comfort/splurge category budgets; **`travel_scenario_compare`** when ranking options against recovery or liquidity thresholds.
3. **Posture:** **`quant_get_balance`** / **`quant_get_cashflow`** when current liquidity, burn, or recent cashflow context is needed before scenarios.
4. **Explicit future assumptions** (e.g. “this month 40k, next 30k”, multi-step income path): prefer **`cashflow_project_runway`** (and related cashflow tools) so overrides enter the **deterministic** path. Use **`quant_simulate_spending`** for **one-off** spend shocks when the user is **not** supplying a full scenario vector — do **not** treat simulation as a substitute for a declared multi-month path.
5. **Recovery:** **`travel_recovery_plan`** for post-trip cash-buffer restoration or debt payoff timeline.
6. **Deep context** (optional): **`quant_deep_scan`** when a fuller balance-sheet / cashflow picture is warranted and allowed.
7. **FX:** **`market_fx_rates`** when trip or quotes differ from ledger currency.
8. **Stress / ruin-style analytics** (only if relevant and user asks): **`cashflow_bankruptcy_prob`** — interpret strictly per tool definitions; do not anthropomorphize.

---

## Concrete budget number rule

When the user asks for a **single recommended budget figure** (e.g. "给我一个具体的安全预算数字", "what's a safe budget", "推荐多少"), you **MUST bind the recommendation to a tool-produced fact_row** rather than asserting a number you "feel" is safe. Do not retreat to qualitative language to avoid citation rules — instead, **make the number a tool output**.

**Required iterative protocol:**

1. **Posture first.** Ensure you have current `Liquid Assets`, `Runway`, `avg_monthly_expense`, `avg_monthly_income` from `quant_get_balance` / `quant_get_cashflow` / `quant_deep_scan` (whichever already ran in this turn — do not re-call needlessly).
2. **Pick a starting candidate** from posture, in the trip's currency. Reasonable seeds for a 7–14 day trip:
   - Aggressive: `0.5 × avg_monthly_expense`
   - Moderate: `1.0 × avg_monthly_expense`
   - Generous: `1.5 × avg_monthly_expense`
   Convert to the trip currency via `market_fx_rates` if needed.
3. **Call `quant_simulate_spending(expense_amount=X, expense_currency=...)`** for **1–3** candidate amounts. Each call yields a `Proposed Spend (<currency amount>)` fact_row (the candidate itself), `Emergency Coverage (Post-Spend @ <currency amount>)`, `Net-Burn Runway (Post-Spend @ <currency amount>)`, `Recovery Months To Restore Spend`, `Concentration Ratio`, and a `risk_assessment.recommendation`. **Each candidate produces its own uniquely-labeled fact_rows** — fact ids are distinct per call (e.g. `q_032` vs `q_041` vs `q_050` for three different `Proposed Spend` candidates).
4. **Pick the recommended number** as the **largest candidate** whose simulation result lands in the user's tolerated band (default: `Emergency Coverage (Post-Spend) ≥ 3 months`, `Net-Burn Runway (Post-Spend)` is not rapidly depleting, and `recommendation` is not "紧急" / "高风险"). If emergency coverage is thin but net-burn runway is `not depleting`, label the trip as **liquidity caution / income-stability dependent**, not categorically unsafe. If all candidates land in `High risk`, recommend the **smallest** candidate and label the trip as `High risk`.
5. **Cite the recommendation** by referencing the `Proposed Spend (<amount>)` fact id from the chosen simulation call (e.g. `[ref:<proposed_spend_fact_id>]`). Do **not** restate the number outside that citation token.
6. **When listing alternative candidates as a comparison** (e.g. a table or bullet list of HKD 10,500 / 15,750 / 21,000), you **MUST** cite the matching `[ref:<proposed_spend_id>]` for each candidate amount, the matching `[ref:<emergency_coverage_post_spend_id>]` for that candidate's post-spend emergency coverage, and the matching `[ref:<net_burn_runway_post_spend_id>]` for the income-stable runway. The fact ids are different per candidate (one `Proposed Spend (...)`, one `Emergency Coverage (Post-Spend @ ...)`, and one `Net-Burn Runway (Post-Spend @ ...)` per simulation call). Never write a bare months figure like "2.8个月" or "2.6个月" — always replace it with the `[ref:...]` for the corresponding post-spend fact id.

**Honesty rule (revised):** A "safe budget ceiling" is **only** valid if it is the `expense_reporting_amount` of a `quant_simulate_spending` call you actually ran. Never invent a ceiling number; never quote a literal currency amount that is not present as a `[ref:…]`-cited fact_row. If the tool calls you ran do not bracket a tolerable answer, say so plainly and either (a) run one more candidate, or (b) report the tested candidates as scenarios and ask the user which band they accept.

---

## Answer shape

1. **Conclusion first** — affordable / cautious / high risk — in plain language (no internal profile slugs).
2. **Assumptions** — bullet list of calendar, party, currency, and scenario inputs.
3. **Destination cost evidence** — researched sources, confidence, and missing price gaps; cite tool facts with `[ref:…]` when emitted.
4. **Scenario comparison** — lean/base/comfort/splurge or the subset requested; cite budgets and post-spend facts.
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
