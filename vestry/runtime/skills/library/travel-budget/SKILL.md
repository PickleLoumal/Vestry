---
name: travel-budget
display_name: Travel budget & affordability
version: "3"
priority: 80
enabled_by_default: true
description: Trip affordability, travel scenarios, FX, runway; tourism research lens + ledger tools + fact-citation.
when_to_use: Travel cost, vacation affordability, post-trip runway, FX, or explicit multi-month income assumptions for a trip.
allowed_tools:
  - ask_user_question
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

Research-informed protocol for **trip cost**, **discretionary travel**, **post-trip runway**, and **hypothetical income paths** tied to vacations. It connects tourism-consumer research (what drives spending and bias) with Vestry’s **deterministic ledger tools** and **fact-citation** — never substituting literature for tool outputs.

## When to use this skill

Apply when the user discusses **travel spending**, **whether a trip fits their finances**, **runway after travel**, **FX across currencies**, **vacation scenario planning**, or supplies **explicit future income/expense assumptions** for a trip window.

You may answer in the user’s language (e.g. Chinese); **numeric claims from tools** still follow **fact-citation** (`[ref:…]` only).

---

## Evidence-informed lens (qualitative only)

Use this section to **frame questions and caveats**, not to invent amounts or “typical trip costs.”

**Structural drivers of tourist expenditure** — Meta-reviews and econometric tourism work routinely treat **income**, **trip packaging vs. self-arranged segments**, **travel party composition (e.g. children)**, **length of stay**, **transport mode**, **destination type**, and **activities** as core covariates in expenditure models (see synthesis discussed in Štefko, Džuka, & Lačný, 2022, and sources cited therein).

**Psychological heterogeneity** — In a large sample of outbound summer tourists, **conscientiousness**, **agreeableness**, and spending-related tendencies (**spendthrift / tightwad / thrift / spending propensity**) correlated with reported expenditure; **tightwad tendency**, **spending propensity**, and **thrift** showed net effects alongside income and trip variables (Štefko, Džuka, & Lačný, 2022).

**Behavioral risk of overspending** — **Loss aversion** and **present bias** predict higher likelihood of **overspending** among leisure travelers in a lab-in-the-field design; **group** decision contexts were associated with choices closer to standard economic benchmarks (Nguyen, 2016).

**Recall and self-estimates** — In paired designs, travelers’ **same-day estimates** of **daily** spending can **understate** recorded expenditures versus a diary-keeping companion (Howard, Lankford, & Havitz, 1991). Treat user-stated trip budgets as **uncertain** unless anchored to booked costs or ledger history.

**Implication for the assistant:** combine **tool-grounded posture** with **explicit assumptions** and **scenario bands**; flag when psychology or recall bias makes a single “safe cap” misleading.

---

## Skill comorbidity

1. If you will cite **any** numeric fact from quant/cashflow/market tools, load **`fact-citation`** via **`Skill`** first (global rule). Then invoke **`travel-budget`** (this file) before domain tools for this topic.
2. Optional: if the user wants explicit step-by-step reasoning visible, **`chain-of-thought`** may be loaded — **user-visible numbers** still obey fact-citation.

---

## Intake checklist (assumptions)

Before concluding, make implicit items explicit. When a missing item is a **finite branch** (pick A/B/C), use **`ask_user_question`** (see below). When you need a **specific number or date** the user has not given, ask a **short free-form** follow-up in prose **or** offer discrete bands via **`ask_user_question`** (e.g. trip length buckets) — do not invent their trip cost.

- **Horizon:** trip dates or month; **duration**; **party size** (adults/children if relevant).
- **Cash vs. booked:** flights/hotels **prepaid** vs. **destination spend** still variable.
- **Currency:** trip currency vs. ledger base currency; need for **`market_fx_rates`**.
- **Income path:** any **stated future** income or expense schedule (multi-month) — route to deterministic cashflow tools (below).
- **Risk tolerance:** are they asking “can I afford” (liquidity + runway) or “what’s the max fun budget” (normative — only if tools support it).

---

## Clarifying with `ask_user_question`

You **may** call **`ask_user_question`** under this skill when a blocking ambiguity has a **small, finite** answer set. Align with the global tool contract:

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

## Tool discipline (routing)

1. **Posture first:** **`quant_get_balance`** / **`quant_get_cashflow`** when current liquidity, burn, or recent cashflow context is needed before scenarios.
2. **Explicit future assumptions** (e.g. “this month 40k, next 30k”, multi-step income path): prefer **`cashflow_project_runway`** (and related cashflow tools) so overrides enter the **deterministic** path. Use **`quant_simulate_spending`** for **one-off** spend shocks when the user is **not** supplying a full scenario vector — do **not** treat simulation as a substitute for a declared multi-month path.
3. **Deep context** (optional): **`quant_deep_scan`** when a fuller balance-sheet / cashflow picture is warranted and allowed.
4. **FX:** **`market_fx_rates`** when trip or quotes differ from ledger currency.
5. **Stress / ruin-style analytics** (only if relevant and user asks): **`cashflow_bankruptcy_prob`** — interpret strictly per tool definitions; do not anthropomorphize.

---

## Affordability bands (no fake precision)

Map conclusions to **ordered bands**, grounded in **tool outputs** and **stated assumptions**:

| Band | Meaning (tool-grounded) |
|------|-------------------------|
| **Comfortable** | Posture + scenario tools show trip spend absorbed without breaching user-stated minimum liquidity/runway thresholds **as computed**. |
| **Caution** | Trip feasible but **sensitivity** is high (small income shock or cost overrun moves posture materially); call out **which assumption** dominates. |
| **High risk** | Scenario tools imply **strained runway**, **negative corridors**, or **breach** of stated reserves — say so plainly. |

## Recommending a concrete budget number

When the user asks for a **single recommended budget figure** (e.g. "给我一个具体的安全预算数字", "what's a safe budget", "推荐多少"), you **MUST bind the recommendation to a tool-produced fact_row** rather than asserting a number you "feel" is safe. Do not retreat to qualitative language to avoid citation rules — instead, **make the number a tool output**.

**Required iterative protocol:**

1. **Posture first.** Ensure you have current `Liquid Assets`, `Runway`, `avg_monthly_expense`, `avg_monthly_income` from `quant_get_balance` / `quant_get_cashflow` / `quant_deep_scan` (whichever already ran in this turn — do not re-call needlessly).
2. **Pick a starting candidate** from posture, in the trip's currency. Reasonable seeds for a 7–14 day trip:
   - Aggressive: `0.5 × avg_monthly_expense`
   - Moderate: `1.0 × avg_monthly_expense`
   - Generous: `1.5 × avg_monthly_expense`
   Convert to the trip currency via `market_fx_rates` if needed.
3. **Call `quant_simulate_spending(expense_amount=X, expense_currency=...)`** for **1–3** candidate amounts. Each call yields a `Proposed Spend (<currency amount>)` fact_row (the candidate itself), `Runway (Post-Spend @ <currency amount>)`, `Concentration Ratio`, and a `risk_assessment.recommendation`. **Each candidate produces its own uniquely-labeled fact_rows** — fact ids are distinct per call (e.g. `q_032` vs `q_041` vs `q_050` for three different `Proposed Spend` candidates).
4. **Pick the recommended number** as the **largest candidate** whose simulation result lands in the user's tolerated band (default: `Runway (Post-Spend) ≥ 3 months` AND `recommendation` is not "紧急" / "高风险"). If all candidates land in `High risk`, recommend the **smallest** candidate and label the trip as `High risk`.
5. **Cite the recommendation** by referencing the `Proposed Spend (<amount>)` fact id from the chosen simulation call (e.g. `[ref:<proposed_spend_fact_id>]`). Do **not** restate the number outside that citation token.
6. **When listing alternative candidates as a comparison** (e.g. a table or bullet list of HKD 10,500 / 15,750 / 21,000), you **MUST** cite the matching `[ref:<proposed_spend_id>]` for each candidate amount AND the matching `[ref:<runway_post_spend_id>]` for that candidate's post-spend runway. The fact ids are different per candidate (one `Proposed Spend (...)` and one `Runway (Post-Spend @ ...)` per simulation call). Never write a bare months figure like "2.8个月" or "2.6个月" — always replace it with the `[ref:...]` for the corresponding `Runway (Post-Spend @ <amount>)` fact id.

**Honesty rule (revised):** A "safe budget ceiling" is **only** valid if it is the `expense_reporting_amount` of a `quant_simulate_spending` call you actually ran. Never invent a ceiling number; never quote a literal currency amount that is not present as a `[ref:…]`-cited fact_row. If the tool calls you ran do not bracket a tolerable answer, say so plainly and either (a) run one more candidate, or (b) report the tested candidates as scenarios and ask the user which band they accept.

---

## Answer shape

1. **Conclusion first** — affordable / cautious / high risk — in plain language (no internal profile slugs).
2. **Assumptions** — bullet list of calendar, party, currency, and scenario inputs.
3. **Evidence** — cite facts with `[ref:…]` per **fact-citation**; never invent amounts.
4. **Caveats** — FX drift, incomplete bookings, psychological overspend risk, recall bias in user estimates (qualitative; no numbers unless from tools).
5. If tools cannot support a precise cap, **state the gap** and offer **next step**: e.g. **`ask_user_question`** for a finite branch, a short free-form ask for a number/date, or a second tool pass once assumptions are known.

---

## Limitations

- Literature informs **bias and structure**, not **your** user’s trip price level — **do not** cite papers as proof of a specific budget number.
- **`quant_simulate_spending`** and runway tools encode **model assumptions**; distinguish **model output** from **household accounting truth**.
- Do not substitute **generic emergency-fund heuristics** from the web for **this user** without tool-backed posture.

---

## References

Howard, D. R., Lankford, S. V., & Havitz, M. E. (1991). A method for authenticating pleasure travel expenditures. *Journal of Travel Research*, *29*(4), 37–40. https://doi.org/10.1177/004728759102900404

Nguyen, Q. (2016). Linking loss aversion and present bias with overspending behavior of tourists: Insights from a lab-in-the-field experiment. *Tourism Management*, *54*, 152–159. https://doi.org/10.1016/j.tourman.2015.11.003

Štefko, R., Džuka, J., & Lačný, M. (2022). Psychological factors of tourist expenditure: Neglected or negligible? *Frontiers in Psychology*, *13*, 942252. https://doi.org/10.3389/fpsyg.2022.942252
