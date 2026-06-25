# Vestry Business Plan — Raw Material (Fragments)

> Working quarry for the full BP. Sources: landing page + core components, `VESTRY_QUICK_BP.md`,
> `VESTRY_MARKET_RESEARCH_BRIEF.md`, and a code-grounded feature map of the repo.
> `❓GRILL` = gap only the founder can fill; resolved answers get folded in as fragments.
> Nothing here is final prose — it is material to be mined and shaped (writing-shape stage).

---

## 0. The thesis & the NARRATIVE RULE

### Narrative rule (read first — two founder corrections so far)
- ❌ Do NOT pitch "an AI assistant with auditable citations." (too narrow — citation is one feature)
- ❌ Do NOT pitch "deterministic ledger core + AI / dual-core." (that's implementation/tech, NOT a
  professional product narrative — meaningless to a buyer/investor as a headline)
- ✅ LEAD with the FUNCTION: **family-office-grade financial judgment for the financially serious who
  are priced out of a real one.** Talk about what it DOES for the user. NOT "平民化 / for everyone".
- 🔒 The "deterministic ledger core / dual-core / how numbers are computed" content is **NOT product
  narrative at all**. It lives ONLY as a footnote / FAQ answer to ONE question: *"where does the data
  come from / why can the numbers be trusted?"* Never put it in positioning, hook, or vision.

### STYLE RULE (founder correction #3) — 踏实 / grounded, never hyperbolic
- Tone = calm, measured, factual. Let numbers and logic carry it. Same restraint as the landing page.
- ❌ Banned: dramatic "tension" language, marketing adjectives, hype ("不可逆的浪潮", "撞上安全真空",
  "该被打破的特权", "颠覆", "巨大", "击中"). No exclamation, no breathless framing.
- ✅ Plain statements. Concrete. Attribute data. If a claim is uncertain, say so. Understatement > overclaim.
- Decision scenarios are ALL real pains (travel / big purchase / home / idle cash / cross-border
  position). Angles A–D are ALL valid — weave them, don't pick one; order them so they read calmly.

### META-RULE (founder correction #6) — OUTCOME not MECHANISM; never expose hole cards
- The BP/deck describes **what it does + the value + the outcome**. NEVER the **how/mechanism**
  (routing, blocking requirement, skill loading, fast-model classifier = architecture → BANNED in
  narrative, FAQ-only at most).
- **Hole cards (DO NOT EXPOSE):** the specific skill catalog, the exact professional methodologies,
  the named frameworks, the count breakdown. In the BP, only *gesture* at "a proprietary library of
  professional financial methodology" — never enumerate. Listing them hands competitors the recipe.
- BP-safe way to say the core: "Vestry applies genuine, professional-grade financial methodology —
  the rigor of an institutional desk / family office — reliably to a person's own finances, instead
  of improvised AI commentary. This proprietary methodology layer is the core and the hardest part to
  copy." (No lists. No mechanism.)

### CORE-OF-CORE (founder correction #5) — ⚠️ INTERNAL ONLY (NOT for BP/deck; hole cards below)
- The **ledger is only the foundation ("base of the base")** — ground truth. NOT the headline.
- The TRUE core differentiation = **the finance-native harness + the professional skills library.**
  [INTERNAL reference only — in the BP describe ONLY as outcome per META-RULE above.] What it is
  (verified in code):
  - A finance-native agent runtime, faithful to Claude Code's skill architecture, purpose-optimized
    for financial reasoning. **3-layer skill activation**: (1) full catalog known; (2) general
    blocking mandate; (3) concurrent fast-model **skill discovery** at bootstrap that semantically
    routes the query to the top-5 skills, injected as a `<system-reminder>`
    (`skill_discovery.py`). The `Skill` tool loads the real `SKILL.md` protocol on demand
    (`skill_tool.py`), per-user enable/disable.
  - **BLOCKING REQUIREMENT** (the key bit): a matched skill MUST be loaded and its protocol followed
    BEFORE any user-visible conclusion; "Never claim a skill's method/framework without having called
    `Skill` for its id." ⇒ the agent is *structurally prevented from faking a methodology*.
  - **~86 professional finance playbooks** (the encoded "research"/IP): `fs-` institutional sell/buy-
    side (initiating coverage, IC memo, tear sheet, equity research, model update, portfolio
    rebalance/monitoring, macro-rates, FX carry, swap-curve, GL recon, unit economics), `inv-`
    valuation/fundamental/technical/options, `lb-` legendary investors (Graham, Buffett moat,
    behavioral finance, asset allocation, tax harvesting), `office-` family office (investment memo,
    DCF), `pf-` planning/retirement/tax/net-worth/savings, `psy-` behavioral coaching.
  - **Real financial engineering, not chat estimates** — proof = landing education module
    (`educationCapitalModel.ts`): PV discounting of a 2038 target, annuity-based required annual
    contribution, year-by-year DCF roll-forward, seeded 2,000-path Monte Carlo with p0/p10/p50/p90
    bands. Deterministic engines compute; Guardian verifies; all on the user's own ledger.
- **Differentiation sentence (BP-safe, OUTCOME-level):** Vestry brings genuine professional-grade
  financial rigor — the kind a family office or institutional desk applies — to an ordinary person's
  own finances, reliably and verifiably, instead of improvised AI commentary. That proprietary
  methodology layer is the core and the hardest part to replicate. (Ledger = trustworthy foundation;
  cross-border = first market.) — NO skill lists, NO mechanism.
- ⚠️ Avoid BOTH: the generic "deterministic ledger + AI / dual-core" phrasing (table-stakes) AND any
  mechanism/catalog detail (hole cards). State the outcome and the category, not the recipe.

### The thesis (professional product narrative)
Until now, one thing separated the wealthy from everyone else with money: **a family office** — a
private team that watches your entire financial life and does four things ordinary people never get:
1. **Models every major decision before you make it**, against your real books (opportunity cost,
   downside, recovery) — not after.
2. **Continuously watches your whole position** — every account, currency, debt, cash flow, goal —
   so "where do I actually stand?" always has an answer.
3. **Turns vague wishes into quantified, guard-railed, continuously-scored plans.**
4. **Runs disciplined professional playbooks** (budgeting, stress tests, rebalancing, funding plans)
   instead of ad-hoc guessing.

(Founder, Q1 = "以上都是": Vestry brings ALL FOUR to the underserved-but-serious segment.)

**Vestry brings that office down-market — to people who are financially serious and complex but
priced out of a real one.** Not a budgeting app (reports the past), not a chatbot (guesses). And
explicitly **NOT "for everyone"**: low-asset, paycheck-to-paycheck users without basic money habits
are not the target — they won't adopt and aren't the wedge.

### POSITIONING / ICP (founder correction #4 — pin this)
- **Target customer:** 准富豪 (aspiring-affluent) + **HENRY** (High Earners, Not Rich Yet) + 中产以上
  (upper-middle and above). Financially serious, digitally native, want control/transparency.
- **Why them:** real complexity (multiple accounts, multi-currency, cross-border, equity comp, debt,
  goals) + growing income/assets + willingness to engage — yet stuck in the gap: "too complex for
  robo, not rich enough for a private bank / family office."
- **Explicitly NOT:** low-asset / paycheck-to-paycheck / no basic financial literacy. Out of scope.
- **Two framings, both kept (not "平民化"):** (a) professional financial judgment has long been gated
  to HNW; (b) Vestry extends family-office-grade capability DOWN to the serious-but-priced-out — not
  to the masses.

### How it delivers that (support layer — credibility, NOT the headline)
Five interlocking subsystems (all implemented in repo) make the above trustworthy and personal:

1. **Deterministic core** — PostgreSQL double-entry ledger (journal entries + signed postings) +
   quant engines: `CashFlowEngine` (runway, shock, bankruptcy prob), `RiskModelEngine` (CVaR, max
   drawdown, stress tests, allocation optimization), `ValuationEngine` (DSCR, amortization, prepay-
   vs-invest NPV/IRR), `ScoringEngine` (burn mean/median/std/MAD/volatility, z-score anomalies,
   liquidity scoring). Multi-currency/FX, credit-card statement cycles, installments, subscriptions,
   budgets, piggy banks, reconciliation.
2. **Probabilistic layer** — LangGraph pipeline: bootstrap → planning → retrieval → tool execution →
   synthesis (Strategist) → verification → [AI critic] → finalize. ScoutAgent (web/x search, market
   data) + QuantAgent + Strategist. **86 skill playbooks** loaded on demand (institutional finance
   research, investing, personal finance, behavioral/psychology, travel).
3. **Trust layer** — every quant/scout output materializes a `FactRow` with a stable ID; Guardian
   deterministically matches numeric claims against facts and flags unsupported ones; optional LLM
   AI-critic; all ledger mutations are **proposal + human-approval gated** (agent proposes, user
   approves, only then the journal is written).
4. **Personalization flywheel** — curated typed memory (4 types: user_profile, feedback,
   financial_state, playbook) + **Dream** overnight consolidation that maintains a 5-section
   financial profile (cashflow_profile, spending_pattern, risk_constraint_profile,
   goals_upcoming_events, evidence_boundary) under an evidence gate (no source → no profile change) +
   quantified goals with guardrails injected into the agent's reasoning.
5. **Broad product surface** — Chat (WS streaming, visible steps), Quant dashboard, Accounts +
   statements + reconciliation, Transactions, Budgets, Categories, Subscriptions, Installments,
   Savings, Goals, Memory, Dream, Skills library UI, CLI.

**Emergent capability (stated as user outcome, not architecture):**
Vestry behaves like a private wealth office that (a) always knows your whole position, (b) models any
decision before you make it, (c) holds you to your own goals and guardrails, and (d) gets sharper
about *you* every night — at software cost, not advisor cost. The data flywheel (more use → richer
private profile → better judgment → more use) is the compounding engine; the deterministic engines +
verification are why its numbers can be trusted. Keep architecture as the "why trust it" footnote.

**Accuracy guardrails (do NOT overclaim — from code review):**
- Goal re-scoring is **on-demand** (API/UI button), not yet a nightly cron. Dream IS a nightly loop.
- CSV import today = admin/CLI "Cookie" format, not universal bank-feed ingestion. No live bank link.
- AI critic defaults OFF; deterministic Guardian is always on.
- No native mobile/desktop client in repo (web SPA + CLI). App Store code is only for sub icons.
- Stage = technical MVP entering validation. No proven paid demand yet.

---

# PART I — WHY NOW

## Module 1 — Industry status & user pain (the hook / 引子)

[HAVE — refined with fresh 2026 web research, sourced]

**(1) A behavioral wave just broke: people are ALREADY using AI as their financial advisor.**
- TD Bank survey (2,500 consumers): Americans using LLMs (ChatGPT/Claude) for financial advice jumped
  **10% (2025) → 55% (2026)**. That makes AI a *more popular* financial advisor than human advisors
  (only ~40% of Americans consult a professional — Gallup 2025). 55% say they'd rather get a
  recommendation from an AI agent. (American Banker / USA Today, 2026.)
- This is the "why now": demand has already voted with its behavior. The question is no longer "will
  people trust AI with money" — they already do. The question is "whose AI, and is it safe?"

**(2) But generic AI is structurally blind and dangerous for money.**
- It doesn't know YOUR books. Klaros/Kasisto (Zor Gorelov): *"'Can I afford a Tesla?' can be answered
  in a polished, engaging way by ChatGPT, but without access to a person's full financial picture …
  the output remains inherently shallow and potentially misleading."* ← perfectly frames Vestry's wedge.
- Hallucination: finance-query hallucination rates cited **3–27% (some studies up to ~41–44%)**;
  banks (JPMorgan, Wells Fargo, Goldman) banned ChatGPT-style tools internally over trust/verification.
- It already costs people money: Pearl.com survey — **19% of Americans lost >$100** following AI
  financial advice (**27% of Gen Z**). Outdated tax law, fabricated data, missing personal context.
- Fix that experts name = exactly Vestry's design: ground in verified data (RAG), human-in-the-loop
  for high-stakes, audit trails. (Use as "why trust" FAQ, NOT narrative.)

**(3) The incumbent tools fail — for structural reasons, not lack of effort.**
- Budgeting apps report the PAST, don't help you decide the future. Mint shut down (Mar 2024): 20M →
  3.6M users (82% active decline); broken bank links eroded trust; users orphaned. Manual entry is the
  #1 failure point (cognitive friction; BJ Fogg: >2-step behaviors don't stick); seeing budget-vs-
  actual triggers shame→avoidance; novelty fades in ~2 weeks. Category is counter-cyclical crisis-ware:
  users churn the moment they're stable (~7.9% avg monthly churn). Subscription fatigue (~2.8 subs/hh).
- Human advice is gated: mass-affluent are "too complex for robo, not liquid enough for advisors"
  (7-figure thresholds). Cerulli: **$25T, 46.9M US households** ($100k–$2M), younger & less advised.
  UK: ~12.3M underserved adults; FCA created a new "targeted support" regime (April 2026) *specifically*
  to bridge the advice gap — regulatory acknowledgment that the gap is real.

**(4) The result is mass, low-grade financial anxiety driven by complexity, not just lack of money.**
- PwC 2026 (3,500 employees): **59% financially stressed; 85% of Gen Z say it hurts their mental
  health; 52% don't feel capable** of managing their finances. Corebridge 2026: ~1 in 4 "extremely/
  very" stressed.
- Root cause is structural: income, bills, savings, debt, goals, multiple accounts all collide; "every
  dollar feels both available and already spoken for." Lack of separation/clarity → constant anxiety.
  Finances are now multi-account, multi-currency, cross-border — none solvable as an isolated tool.

**The Module-1 synthesis (the hook):** Demand already crossed the line — half the population now asks
AI about money — but they're asking a tool that can't see their books, hallucinates, and is already
losing them money; while the safe alternative (a real financial office that knows your whole picture
and reasons before you act) has only ever existed for the wealthy. That gap is the opening.

[Impossible triangle, optional framing] financial services = **professional × fast × low-barrier**;
historically pick two. Vestry's claim: collapse the triangle.

✅ RESOLVED (founder): all decision scenarios + all angles A–D are real pains → weave all, grounded tone.

### Module 1 — 叙事骨架 (grounded draft, 踏实文风)

**1. 个人财务在变复杂。** 过去十几年，普通人的财务从"收入—支出"两条线，变成多账户、多币种、跨地区，
叠加信用卡账期、分期、订阅、债务、储蓄目标与长期规划，而且彼此牵连。一次旅行、一笔大额采购、一次搬家、
一笔闲置现金的处置，都不再是孤立选择，而是同时牵动现金流、净值、应急储备和未来承诺的连锁问题。多数人
手里没有能把这些放在一起看的工具，于是每个决定大多只能靠感觉。

**2. 人们已经在把这些问题交给 AI。** 2026 年，用 ChatGPT、Claude 这类工具咨询财务问题的美国人，从一年
前的 10% 升到 55%（TD Bank），已超过咨询真人顾问的比例（约 40%，Gallup）。需求是真实的，而且已经发生。

**3. 但通用 AI 看不到你的账本。** 通用模型不掌握用户真实的财务数据。一位从业者的说法很有代表性："我买
得起特斯拉吗"这类问题，ChatGPT 能答得很流畅，但在不了解你完整财务状况时，答案往往肤浅、甚至误导。金融类
问题的幻觉率在不同研究中介于 3%–27%（部分高达约 44%）；已有 19% 的美国人因听从 AI 的财务建议亏损超过
100 美元（Gen Z 为 27%）。

**4. 原有的两类方案各有结构性缺口。** 记账类 App 记录的是已发生的事，帮不上"接下来该不该做"；它们依赖
手动录入、留存率低，代表产品 Mint 已于 2024 年关停（用户从约 2000 万降至 360 万）。真人顾问能给判断，但
成本高，通常只覆盖资产规模较高的人群——中产富裕层"对自动化太复杂，对传统顾问又不够有钱"，长期处在服务
空白中（Cerulli 估算约 4690 万美国家庭、合计约 25 万亿美元资产）。

**5. 结果是普遍的、由复杂度驱动的财务焦虑。** PwC 2026 调研显示 59% 的人对自身财务有压力，Gen Z 中 85%
认为这影响了心理健康，52% 觉得自己没有能力管好财务。根源往往不是收入不足，而是缺少一个能理清全局、并在
决定之前给出判断的角色。

**收束（接 Module 2）：** 需求已经出现，供给却没跟上。能持续了解你全部情况、并在你行动前替你把账算清楚的
"财务判断"，至今基本只属于请得起家族办公室的少数人。

## Module 2 — Structural inequality (advice only serves the few)

[HAVE]
- Advice gap is real: McKinsey projects 90k–110k US advisor shortfall by 2034; human advisory can't
  hire its way downmarket. Advisors move upmarket; mass-affluent/emerging-wealth left in a void.
- Cerulli: US $100k–$2M households = ~$25T opportunity, younger, less advised, want streamlined help.
- Holistic-advice demand: McKinsey — share of US affluent/HNW seeking holistic advice 29% (2018) →
  52% (2023).
- The core injustice: high-quality financial judgment is gated behind high entry thresholds and long
  response cycles. People only get professional judgment AFTER the problem happened. Financial
  learning is trial-and-error, and the cost of error is highest exactly in the early wealth-building
  years when timely feedback matters most. (Founder's first-hand observation from inside a family
  office.)

✅ RESOLVED (founder, Round 1 Q1 = "以上都是"): the family-office function to democratize is ALL of:
  (1) decision-pre-modeling against real books; (2) continuous whole-position monitoring;
  (3) wishes → quantified goals + guardrails, continuously scored; (4) disciplined professional
  playbooks. Vestry = "a family office for everyone." This is the BP's center of gravity.
  → Need a concrete real scene from inside the family office for ONE of these (color for the deck).

[HAVE — fresh 2026 web research, sourced]

**The mechanism: cost-to-serve is labor-bound and does NOT scale down.**
- Serving one advised client costs ~$6,000 median / ~$10,400 avg per year in the US (Fidelity);
  ~£1,500–£4,000 in the UK. It's mostly human time, so it can't be cut to near-zero.
- Therefore providers must set asset minimums to stay profitable — which mechanically excludes
  everyone below the line. A real firm raised its minimum $100k → $300k because it "was losing money
  serving clients whose revenue didn't justify the expense" (Kitces). Sub-minimum households "consume
  disproportionate advisor time, generate below-average fees, and rarely graduate — most stay small
  indefinitely," so the mass-affluent get "quietly de-prioritized" toward HNW/UHNW (Datos Insights).

**The exclusion ladder (2026 thresholds):**
- Entry private banking $500k–$1M → mid-tier $1M–$5M → premium UHNW $5M–$25M → family-office tier
  $25M+ → **single-family office viable only at ~$100M–$250M+** (annual operating cost $1M–$3M+, avg
  $3.2M per JPM 2026; $6.6M at $1B+; staff = ~67% of cost). The best version of the service starts at
  ~$100M.

**The scale of who's excluded:**
- UK advice gap = **14.6M adults in 2026** (up from 12M in 2025), >£1tn in assets (Boring Money).
- US: ~90% receive no professional advice; only ~41% use an advisor. Globally only ~41% of mass
  affluent seek professional advice.

**The service being withheld is valuable, not useless.**
- People with an advisor are markedly more confident: 94% vs 83% confident covering essential
  retirement costs; 86% vs 68% for nonessential (2025 Global Retirement Pulse). Exclusion has a cost.

**The sharp point:** whether you get continuous financial judgment is decided by how much money you
ALREADY have — because the delivery mechanism (human labor) has a fixed cost floor. The most complete
version (a family office = the four behaviors above) is gated at ~$100M. → sets up Module 3: an AI
delivery mechanism is the first thing whose cost does NOT scale with the number of clients, which is
what makes breaking this floor possible. (Keep that as the bridge, not a hype line.)

### Module 2 — 叙事骨架 (grounded, D 组合：成本机制骨架 + 家办锚点收尾 + 规模点缀)

**1. 谁能得到持续的财务判断，几乎只取决于他已经有多少钱。** 真人顾问能提供有价值的判断——有顾问的人在
退休准备上的信心明显更高（覆盖必要开支的信心为 94% 对 83%）。但这套服务能否落到你头上，基本由一个变量
决定：你的资产规模。

**2. 原因是成本结构，不是意愿。** 服务一个客户的成本主要是人力，降不下来：美国一个受顾问服务的客户年成本
中位约 6,000 美元、均值约 10,000 美元。靠人力交付意味着成本不随客户增多而摊薄，机构必须设资产门槛才能
盈利。一家顾问公司就把最低门槛从 10 万美元提到 30 万美元，理由直白——"服务这些客户在亏钱"；门槛以下的
客户被发现"占用过多时间、费率偏低、且极少升级"，于是被系统性地降级。

**3. 于是形成一条清晰的排除阶梯。** 入门私人银行约 50 万–100 万美元起，中端 100 万–500 万，高端 500 万–
2,500 万，家办层 2,500 万以上；一个真正的单一家族办公室（即那四件事的完整版）通常要到 1 亿–2.5 亿美元才
划算（年运营成本 100 万–300 万美元以上）。判断质量越高，门槛越高；最完整的那一版，长期只属于最顶端的
极少数人。

**4. 被挡在门外的不是少数人。** 英国 2026 年的"建议缺口"达 1,460 万成年人（一年前为 1,200 万），涉及超过
1 万亿英镑资产；美国约 90% 的人得不到专业财务建议。

**5. 真正的空白在中间。** 我们关注的不是资产很低、尚无基本理财习惯的人群——他们本就不是这套服务的对象。
真正被结构性辜负的，是收入与资产在快速增长、财务已经变复杂、却还没到私行/家办门槛的那群人：准富豪、
HENRY（高收入未富裕）、中产以上。他们对自动化工具"太复杂"，对真人顾问又"还不够有钱"，长期处在无人服务的
中间地带。

**收束（接 Module 3）：** 问题的根子在交付方式——只要判断还得靠人力一对一交付，成本底线就降不下来，这条
排除阶梯就会一直存在。要打破它，需要一种成本不随客户数量增长的新交付方式。

## Module 3 — AI capability inflection (why the timing is now)

[HAVE]
- Supply-demand-infrastructure convergence (not just "AI is hot"): (1) finances complexifying;
  (2) advisor capacity constrained; (3) Asia digital-advice acceptance rising (~80% would consider
  remote/digital advisory; McKinsey); (4) data access institutionalizing (CFPB Personal Financial
  Data Rights, staged from 2026); (5) incumbents validating AI in wealth workflows.
- Incumbent validation: Morgan Stanley AI Assistant 98% advisor-team adoption; Citi AskWealth; BofA
  Erica (non-LLM). BUT these are advisor-productivity / bank-contained tools — NOT user-owned
  personal financial intelligence.
- Agent capability crossing the threshold: models can now do tool-calling, multi-step reasoning,
  retrieval, and route to deterministic engines — making "agentic financial engineering" viable
  where a year ago it was a demo.

[HAVE — fresh 2026 web research, sourced]

**Two inflections happened at once; together they answer Module 2's "delivery mechanism that doesn't
scale with clients."**

**(1) AI agents crossed from demo to production (2025→2026).**
- 2026 widely called "the year of the AI agent": models crossed the threshold for reliable multi-step
  autonomous work; orchestration tooling matured (LangGraph, CrewAI, AutoGen); MCP standardized
  tool-calling (>9,400 published servers by Q2 2026).
- Gartner: 40% of enterprise apps will embed AI agents by end of 2026 (up from <5% in 2025). Agentic
  market ~$7.8B → $52B+ by 2030. Pilot→production conversion ~18%→31% in one quarter (Q1→Q2 2026).
- Industry consensus (Forrester AEGIS; "harness engineering"): durable value is NOT raw model power —
  it's the **harness** (verification loops, state, observability, policy/permission enforcement) that
  makes autonomous systems trustworthy for consequential work. ← this is "why now" AND "why hard"
  (sets up the moat in M8). Note: Vestry is built exactly this way; keep the build detail in FAQ.

**(2) The cost of a fixed level of intelligence is collapsing (~10x/year).**
- "LLMflation" (a16z): cost to hit a fixed capability bar falls ~10x/year. GPT-3.5-class: $20/M tokens
  (Nov 2022) → $0.07/M (Oct 2024), ~280x in 2 yrs. GPT-4-equivalent: ~$60/M (2021) → ~$0.40/M (2026),
  150–1000x. Driven by software/architecture (MoE, quantization, distillation), so it ships
  continuously. Bifurcation: commodity inference approaching free; frontier reasoning holds a premium
  (~31x). Pace likely moderating to ~3–5x/yr through 2027.
- Honest caveat (→ M11 token control): agentic workloads use far more tokens per task, so total spend
  can rise even as per-token falls. Vestry mitigates via deterministic engines (math off the LLM),
  on-demand skill loading, context compaction.

**(3) AI is already landing in financial workflows (validation, but the gap is the opening).**
- Morgan Stanley AI assistant ~98% advisor-team adoption; Citi AskWealth. But these are advisor-
  productivity / bank-contained tools — NOT user-owned financial intelligence for the M2 segment.

**Module 3 logic:** the delivery mechanism whose cost doesn't scale per client now exists — agents
reliable enough for consequential, multi-step financial work, plus collapsing cost of that
intelligence. For the first time the four family-office behaviors can be delivered by software at
near-zero marginal cost per client, which is what breaks the cost-to-serve floor from Module 2.

**Risk to thread:** don't let "AI got cheap + capable" read as "anyone/OpenAI can do this." The unlock
that's hard = domain integration + the trust harness, not the model. (Decide whether to pre-empt this
here or in M8.)

### Module 3 — 叙事骨架 (grounded, D 组合 + (i) 预埋)

**1. 现在"能做了"：AI 从会聊天，变成能完成有后果的多步工作。** 2025–2026 年，大模型跨过了可靠完成多步
自主任务的门槛，编排框架（如 LangGraph）走向稳定，工具调用被 MCP 标准化。AI 因此从对话玩具变成能执行连续
流程的系统：检索数据、调用计算、自我核对，再给出结论。Gartner 预计到 2026 年底 40% 的企业应用会内嵌 AI
agent（2025 年还不到 5%）；试点转生产的比例一个季度内从 18% 升到 31%。对财务这种"先算清楚再判断"的场景，
这一步是关键——它意味着 AI 能围绕真实数据做事，而不只是凭印象作答。

**2. 现在"做得起了"：同等智能的成本每年下降约 10 倍。** 达到同一能力水平的推理成本，过去几年每年下降约一个
数量级（a16z 称之为 "LLMflation"）：GPT-3.5 级别从 2022 年底每百万 token 约 20 美元降到 2024 年底约 0.07
美元，两年约 280 倍；GPT-4 级别从 2021 年约 60 美元降到 2026 年约 0.40 美元。驱动力主要是软件与架构创新，
因此仍在持续。

**3. 两条合起来，才真正打破 Module 2 的成本底线。** 真人顾问的成本靠人力、降不下来；以 AI 为交付方式，边际
成本几乎不随客户数量增长。这是第一次，前面那"家办四件事"——决策前建模、全局监控、目标量化与护栏、专业
流程——有可能以软件的成本交付给请不起家办的人，而不再依赖一对一的人力。

**4. 方向已被验证。** 摩根士丹利的 AI 助手在其顾问团队采用率约 98%，花旗推出 AskWealth。但它们几乎都是给
顾问用的效率工具或绑定在某家银行内部的助手；面向用户本人、跨机构、以用户自己账本为中心的版本仍是空白。

**5.（预埋，接 Module 8）** 让这件事成为可能的是模型能力的普及；但真正难做、也真正构成壁垒的不是模型本身
——谁都能调用同样的模型——而是把它和真实财务领域整合、并让自主推理在钱的问题上足够可信的那套工程。后者
才是 Vestry 的重点，在 Module 8 展开。

---

# PART II — THE WHAT

## Module 4 — Positioning & core differentiation

[HAVE]
- One-liner candidates:
  - "Ask Vestry before your next move." / "Stop guessing with your finances."
  - A ledger-native personal financial intelligence system — a private CFO that reasons over YOUR
    actual books.
- Three product principles (landing): designed for constant change (real-time model of cash flows,
  card cycles, goals); built around you (adapts to your goals/habits/lifestyle); calculations are
  absolute (deterministic ledger, AI never guesses numbers).
- Differentiation vs budgeting app: budgeting app reports the past (pie chart of last month); Vestry
  reasons over a live double-entry ledger to answer "should I commit to this next quarter?"
- Differentiation vs ChatGPT-about-money: no link to your books, no memory, will invent a number.
  Vestry: figures computed by code, cited to source, verified before you read them.
- (Dual-core "deterministic ledger + AI" → FAQ-only, NOT differentiation; competitors already claim it.)

[HAVE — fresh 2026 competitive research, sourced]

**The crowded field (4 tiers, 2026):** behavioral coach (Cleo — App Store 4.5→2.9, FTC settlement);
subscription killer (Rocket Money); all-in-one dashboards (Monarch ~$25M ARR $99/yr; Copilot $95/yr);
budgeting + AI tutor (YNAB); AI-first robo (Frec, Compound, Range); **AI financial advisors (closest):
Origin + newcomers Hiro, Tendi, Parthean.**

**⚠️ The two closest comps already own the messaging Vestry might have used:**
- **Origin** = "first SEC-regulated AI financial advisor." Multi-agent (Claude/GPT/Gemini/Perplexity),
  150+ MCP tools, **deterministic computational engines for the math**, 100–138 compliance checks per
  answer. **CFP exam 98.3% over 6,000 Qs vs human CFP avg 79.5% (GPT-5 93.8%, Opus 4 91.4%).** SOC2 /
  GDPR / SEC-registered, 100k+ users, $1 first yr then $99/yr. Tagline: "advisor-grade guidance once
  reserved for the wealthy." US / Plaid-centric.
- **Richify "Felix — AI CFO"** = "your personal CFO; a company has a CFO to keep the whole picture
  straight, Felix does that on your numbers"; "coordinates a team of specialist agents"; multi-currency
  default; "never tells you what to do — shows the picture only (no advice)." 25k+ users, global.

**⇒ Conclusion for positioning:** "AI CFO / family office for everyone" metaphor (Richify) and
"deterministic + multi-agent + advisor-grade" tech (Origin) are now TABLE STAKES, not differentiation.
Vestry's real wedge must be elsewhere. After honest scrubbing against Origin's actual capabilities
(subreddit research), only TWO are clean product/market differentiators; C is moat-only; D is NOT a
differentiator:
  - **(A) Ledger-native / true double-entry bookkeeping [CLEAN DIFFERENTIATOR]** — others aggregate +
    categorize Plaid feeds; Vestry builds a real double-entry ledger, entries by sentence,
    installments/subscriptions/statement cycles/FX as first-class. An accounting system, not a
    dashboard. Directly fixes Origin's worst, recurring complaints: net-worth wrecked by transfers/
    reconnects, history wipes, sync latency. ("numbers are real because the books are real.")
  - **(B) Cross-border / Asia-first [CLEAN DIFFERENTIATOR]** — Origin is US/SEC/Plaid-bound (US-only
    mobile; tax/investing/CFP US-core, only just adding intl property). A whole cohort (Richify,
    PopaDex, Settel, InvestMates) exists because US apps fail cross-border. Vestry (HK/Asia, 178
    currencies, FX execution) fits the HENRY/expat/Asia gap Origin doesn't serve.
  - **(C) Dream-depth personalization + data flywheel [MOAT, not a M4 lead]** — Origin ALREADY shipped
    basic "remember this" memory; so "has memory" is NOT a differentiator. Vestry's edge is only the
    DEPTH (overnight, evidence-gated, 5-section profile, goal re-scoring). Treat as Module 8 moat, not
    a Module 4 headline.
  - **(D) Decision-before-you-act modeling [NOT a differentiator — founder correction]** — Origin also
    does life-event modeling / Monte Carlo / "can I afford parental leave?". Keep as a core use case /
    demo, but do NOT claim it as differentiation.

✅ RESOLVED (founder):
- SPINE = **③ A-lead (ledger-native) + B-wedge (cross-border/Asia)**. C(Dream)→M8 moat; D(decision
  modeling)→demo only, not a claim.
- **Add the "usable real ledger" automation story** (founder: "see my ToolPermission card"). The hard
  part of a real ledger is entry friction (= Module 1's #1 reason budgeting apps die). Vestry's
  automation that solves it (all implemented):
  - one sentence → structured double-entry **proposal** (ToolPermissionCard / proposal card), account/
    category/tags **pre-filled by `bookkeeping_suggest_defaults` + `HabitService`** (deterministic
    fuzzy match vs your own recent rows; Chinese n-gram aware);
  - installments / subscriptions / FX become first-class from a single sentence;
  - **`ask_user_question`** asks a targeted micro-question ONLY when genuinely ambiguous
    (account/amount/date/merchant/tag) — clarify-then-commit;
  - inline-editable per item, **one-tap approve**; nothing posts until you approve.
  This is the moat-grade work that makes "ledger-native" actually usable for a consumer — the reason
  others chose aggregation (and inherited its fragility).
- 4th axis (2a, STRONG parallel claim): **no money movement + no product-selling + not a licensed
  advisor (today)** → no conflict of interest, lighter regulatory surface, cross-border-capable.
- Boundary 1 (3a): **decision-support only — never moves the user's money.**
- Boundary 2 (4b): licensing kept as a **future option** (not foreclosed); today deliberately non-RIA.

### Module 4 — 叙事骨架 (grounded; 核心=harness/skills，账本=地基，跨境=楔子)

**1. 一句话定位。** Vestry 是一个以你自己的账本为基础、用真正的专业方法替你做财务判断的私人财务办公室，
面向财务已经复杂、却请不起家办的人：跨境、多账户、收入与资产在增长的 HENRY / 准富豪 / 中产以上。

**2. 真正的核心：把专业级的财务方法，可靠地用在普通人的钱上。** 大多数产品到"看清数字 + 对话"为止。Vestry
的不同，不在于功能多少，而在于它处理你的财务问题时，依据的是专业机构和家族办公室真正在用的那套分析方法与
判断标准，而不是 AI 的即兴发挥。同一个问题，它给出的不是一句"听起来合理"的建议，而是一份经得起专业推敲、
可以让你据此做决定的分析。这套专有的专业方法体系，是 Vestry 最深、也最难被复制的部分。

**3. 它给出的是真正的分析，不是聊天估算。** 以教育金规划为例：Vestry 不会丢一句感性建议，而是把未来的教育
目标折算到今天、给出从现在起每年需要投入多少，并模拟不同市场情形下的结果区间，让你看到"乐观、中性、保守"
分别意味着什么。每个数字都基于你自己的账本、并经过核验。这是家族办公室分析师会替客户做的工作，被做进了
软件、且让更多人用得到。

**4. 账本是地基，不是卖点——但地基必须是真的。** 上面这套专业判断要站得住，前提是脚下有一套真实、准确的
账本。Vestry 坚持用一套会平账的真账本（转账不会被误记成支出、净值不会平白"掉坑"），而不是把可靠性押在
易断的银行聚合上——后者正是 Origin、Monarch、已关停的 Mint 社区里"净值掉坑、历史被清、连接频繁断"等最高频
抱怨的根源。为了让普通人真愿意用，Vestry 在录入体验上下了很大功夫：用日常一句话说出一笔，它就帮你整理成
规范账目，只在真有歧义时才问你一句。**没有真实账本，再好的方法也是空中楼阁——这是地基，不是噱头。**

**5. 市场楔子（B）：跨境 / 亚洲。** 同样的能力，先打一个被现有玩家忽视的市场。Origin 移动端只在美国，税务、
投资、顾问都以美国体系为内核，最近才开始加"国际房产"这类边角功能。Vestry 原生支持多币种与真实汇率，服务
香港/亚洲的跨境 HENRY 与外派人群——也是创始人最了解的市场。

**6. 一条清醒的边界：不动钱、不卖产品、（当前）不持牌。** Vestry 处理记录、计算、计划与情景，不替你转账、
不下单、不卖任何金融产品。好处有三：没有"推荐你买什么"的利益冲突、监管负担更轻、因此能跨境运作。（持牌是
未来视市场再定的选项，但"永不替用户动钱"是长期红线。）

**7. 全局一句话（核心）：** 投资人需要记住的差异化是——**Vestry 把家族办公室和专业机构那种级别的财务分析
与判断，可靠地用在了一个普通人自己的账本上。** 真实账本是它可信的地基，跨境是它先打的市场。（这套专业方法
体系为什么难被复制，留到 Module 8。）

## Module 5 — 技术架构（=指向独立尽调文档）

✅ RESOLVED (founder corrections):
- Module 5 NOT a narrative beat and NOT "极致体验/前端 + RAG/Agentic"。它是一份**独立的工程式"技术与
  架构概览"尽调文档** → `VESTRY_TECH_ARCHITECTURE.md`（已写，分级开放：Tier0 pitch / Tier1 NDA / Tier2 走查）。
- 写作层级 = 架构概览（组件 + 数据流 + 可靠/可扩展/安全）；**底牌（专有方法论清单/机制）只点名不展开**。
- 依据 `pitch-deck`（12 页框架无独立技术页）+ `data-room`（技术架构属 Section 5 尽调材料、分级开放）。

### Module 5 — BP 正文用简述（一段，指向文档）
Vestry 不是对话套壳，也不是账户聚合仪表盘，而是一套分层系统：底层是确定性的财务数据与计算（真实复式
账本 + 金融工程引擎），其上是受约束的 AI 推理与专业方法论，再上是数字核验、人工批准闸门与面向用户的应用。
工程成熟度可验证：200+ 测试模块、38 个数据库迁移、结构化日志与链路追踪——是生产级系统而非演示原型。完整的
技术与架构概览、可靠性、安全与合规姿态，见独立尽调文档《技术与架构概览》（按意向分级开放）。

## Module 6 — Product demo (core flow)

[HAVE]
- Worked examples already designed (landing mock data): full financial check-up ("am I on track?");
  Tokyo affordability (life-event opportunity cost on net worth); idle-cash deployment; education
  funding (HKIS + US/UK, 2038 target discounted to hurdle rate, percentile bands); one-time-purchase
  spend-shock test (emergency coverage, net-burn runway, recovery months, concentration ratio);
  home-move balance-sheet test; reward-buy vs own distribution.
- Bookkeeping flow: natural language → structured, validated, double-entry ledger entries; micro-
  questions before committing; installments → 12-month schedule from one sentence; subscriptions →
  billing cycle/card/posting rules locked to balance sheet.
- The "watch the team work" flow: ledger queries, web searches, skill loads streamed live; numbers
  underlined + cited; Guardian re-checks before answer ships.

✅ SKIPPED (founder): M6 demo will be a recorded screen capture, produced later by founder. No BP prose
needed now. (Keep the worked examples above as reference for what to record.)

---

# PART III — THE MARKET & THE MOAT

## Module 7 — TAM / SAM / SOM

[HAVE]
- Personal finance apps market: ~$31.7B (2025) → ~$173.6B (2035), ~20.8% CAGR (Research Nester;
  directional). AI-PFM: ~$1.62B (2025) → ~$2.55B (2030) (TBRC).
- Asia affluent/mass-affluent ($100k–$1M investable): ~$2.7T (2021) → ~$4.7T (2026) (McKinsey).
  HK private wealth AUM HKD 10.4T end-2024 (+15% YoY).
- WealthTech flows: $500B–$700B new personal asset flows could move to WealthTechs by 2028 in APAC;
  >75% from mass/affluent/HNWI (McKinsey). ~50% willing to pay 10–20% of traditional fees.
- Use market-size reports LIGHTLY (definitions vary). Prefer bottoms-up.

[HAVE — fresh 2026 bottoms-up research, sourced]

**ICP population anchors (for bottoms-up, not top-down TAM):**
- **HENRY (US):** ~27M households (strict, income $250k–500k, top 2–3%); ~36M (broad, $100k–250k);
  high earners overall ~44M (~1/3 of US households).
- **Asia mass-affluent + affluent wealth pool:** ~$4.7T by 2026 (from $2.7T in 2021) (McKinsey).
- **Singapore affluent** (liquid $50k–$1M mass-affluent + HNW): ~1.64M people by 2026 (~35% of pop).
- **Hong Kong:** affluent ≈ 56.7% of population (2021, GlobalData; incl. $50k–$1M mass-affluent);
  multimillionaires (net assets >HKD10M) ≈ 395k (2025); USD-$1M-liquid HNWIs ≈ 188.3k (2025).
- **Pricing benchmark:** Origin / Monarch ≈ $99/yr; premium AI-finance can support ~$100–300/yr.
- ⚠️ HK professional **expat population down ~35–40% since 2020** → DON'T lean on "HK expats"; frame as
  "digitally-native cross-border mass-affluent across Asia hubs (HK + SG + …)".
- Top-down sanity check only (use lightly): PFM apps ~$31.7B (2025); AI-PFM ~$1.6–2.5B.

**Bottoms-up TAM/SAM/SOM framework (fill with founder's beachhead + price + penetration):**
- **SOM (beachhead, 3–5 yr):** HK + SG digitally-native mass-affluent/HENRY early adopters × penetration
  × ARPU. (e.g., if reachable beachhead ≈ N people, at $X/yr, capture Y% → $ SOM.)
- **SAM (serviceable):** cross-border / Asia-first digitally-native mass-affluent + HENRY (the segment
  Vestry's cross-border + no-license positioning can actually serve).
- **TAM (global):** global digitally-native mass-affluent + HENRY who'd pay for personal financial
  intelligence × ARPU; cross-checked against PFM/AI-PFM market size top-down.

✅ DONE via `market-research` skill → full analysis in `VESTRY_MARKET_SIZING.md` (top-down + bottom-up +
reconciliation + sensitivity + sources). Numbers below are assumption-based (ARPU $120/yr; HK+SG
beachhead ~1M; penetration 1–3%) and recomputable if founder overrides the 3 knobs.

### Module 7 — 叙事骨架 (grounded; 自下而上为主)

**1. 市场(窄定义,不用虚荣 TAM)。** Vestry 面向数字化、财务已复杂的中产富裕与 HENRY 个人,提供订阅制
AI 个人财务智能,跨境/亚洲优先。它替代的是他们今天在"$99/年级别的理财订阅"和"请不起的顾问 / 不可信的
通用 AI"之间的凑合。

**2. TAM。** 全球中产富裕约 6.13 亿人(持有全球 ~39% 财富,UBS),个人理财 App 品类约 \$31.7B(2025)、
以 ~20.8% 年增速奔向 2035 年的 ~\$173.6B;其中 AI 理财是增长最快的窄口径。按"人数 × ARPU"自下而上,
TAM 量级约 **\$30–74B/年且高速增长**——重点是增速与 AI 采用拐点(用 AI 问财务的人一年内由 10% 升到 55%),
不是某个大数。

**3. SAM(可服务:跨境/亚洲数字化中产富裕 + HENRY)。** 约 **2,000 万人**(假设,区间 1,500–3,000 万),
对应 **≈ \$2–4B/年**——正好落在"当前 AI 理财 \$2.5B"与"个人理财 App \$31.7B"之间,口径一致。

**4. SOM(滩头:香港 + 新加坡,3–5 年)。** 港新可触达的数字化中产富裕/HENRY 约 **100 万人**(港 25–44 岁
在职 141 万、新富裕 164 万,取其中数字化、跨境、双语子集);保守渗透 1–3% = **1–3 万付费用户**,按
\$120/年 ≈ **\$1.2–3.6M ARR**。即便三项假设同时取悲观端,SOM 仍在百万美元 ARR 量级——足以支撑 seed→A。

**5. 扩张路径。** 港新 → 更广亚洲数字化中产富裕 → 全球跨境/外派 HENRY,每一步复用同一套跨境账本能力。

**6. 诚实标注。** 以上为"基于明确假设 + 区间"的测算;WTP 与渗透率是最大不确定项,将在 alpha 阶段做成可
验证里程碑(接 M14)。完整方法、来源与敏感性见《市场测算》文档。

### 仍可由创始人覆盖(覆盖后重算全表)
1. 滩头精确定义与可触达人数(默认 ~100 万)。 2. ARPU/定价(默认 \$120/年)。 3. 3–5 年渗透率(默认 1–3%)。
4. deck 地理框:(a) 港/亚洲为主轴 ←默认 / (b) 全球叙事 + 亚洲滩头。

## Module 8 — Competition & moat (data flywheel + technical barrier)

[HAVE]
- Comp set is NOT Mint/YNAB/robo. It's the emerging AI-financial-advisor / financial-OS category:
  - Origin (SEC-regulated AI advisor, multi-agent, deterministic compute, 100+ compliance checks).
  - Cross-border PFM: PocketSmith, Vissu, Borderless Budget, Spendly.
  - Turoid (HK/SG family-office agentic AI).
[HAVE — fresh 2026 moat/defensibility research, sourced]

**The 2026 moat consensus (multiple VCs + Finch Capital "State of AI in FinTech"):**
- Foundation models commoditizing (~10x/yr) → "thin wrapper" = NO moat. Aggregation/categorization/
  insight are now commodity.
- Only 3 real moat types: (1) **data network / usage→feedback flywheel** (compounds, hard to copy);
  (2) **workflow ownership / system-of-record** → high org switching cost; (3) **embedded judgment +
  compliance** ("process engineering is the last defensible advantage"; **better models COMPOUND this
  layer, not erode it** — reliability/scaffolding lives here).
- FinTech-specific: **"own the fin"** — own the ledger/risk, don't rent it. AI REINFORCES fintech moats
  (Finch Capital: in the AI sell-off, fintech index −19% vs SaaS −32%).
- Data caveat (honesty): "data alone is not a moat" — only when it feeds a decision loop a rival can't
  replicate. Accumulation is a head start; the moat is the loop that refills faster than it's copied.

**⚠️ THE REAL THREAT (must appear in BP as honest risk): the conversational-AI unbundling.**
- "Unbundling of the budget app" (2026): OpenAI acquired Hiro Finance's team (Apr 2026) + Plaid
  integration → the AI surface absorbs aggregation/categorization/net-worth/insight at ~zero marginal
  cost. Of 7 PFM "jobs", only 3 survive: **methodology (friction-based behavior change), goal-commitment,
  collaboration/relationship.** A pure "aggregate+insight" app gets hollowed out.
- ⇒ Vestry must NOT rest on the 4 commodity jobs. Its value must live in the survivors + deeper:
  **own-the-ledger (system of record), embedded professional methodology + verification (process
  engineering), and the compounding personal profile (switching cost).** This is the strategic mandate,
  not just defense.

**Vestry's honest moat stack (mapped to the consensus):**
- **(M1) System of record / "own the fin":** Vestry owns the user's real double-entry ledger (not
  rented aggregation) → becomes the operational context of the household's finances → personal switching
  cost (your whole financial history + memory live here). Strongest fintech moat per research.
- **(M2) Embedded professional methodology + verification (process engineering):** the proprietary
  methodology layer (named, not detailed) + reliability scaffolding — explicitly the "last defensible
  advantage"; stronger as models improve. This is the honest answer to "why won't OpenAI do it."
- **(M3) Compounding personal profile (Dream + memory):** a usage→knows-you-better loop → switching
  cost. HONEST: this is a single-player data/lock-in effect, NOT a classic multi-user network effect;
  frame as switching cost, don't overclaim "network effect."
- **(M4) Structural positioning rivals can't easily copy:** cross-border / Asia (US-bound rivals can't
  follow) + no-conflict / no-product-selling (Origin/banks would cannibalize their own revenue).

**Honest "why won't X do it":**
- **OpenAI / big labs:** they ARE absorbing the commodity layer (real threat to thin apps) — but won't
  hold your real books as system-of-record, encode+enforce professional methodology with verification on
  your data, take the no-conflict/trust posture, or go deep cross-border vertical. PF is a feature for
  them, not a vertical product. Vestry survives by living in the defensible jobs.
- **Origin:** US-bound (regulatory/Plaid/tax/DriveWealth); aggregation-based (ledger-native = foundational
  rewrite); sells products (no-conflict cannibalizes); distribution moat is US employers.
- **Big banks:** single-institution view, conflict of interest, slow, advisor-tools not user-owned,
  can't be cross-institution-neutral.

✅ RESOLVED (founder): moat ranking = **M2 (methodology/process-engineering) + M1 (own-the-ledger) LEAD;
M3 (compounding profile) + M4 (cross-border + no-conflict) SUPPORT.** Accept the strategic red line
(don't compete on the 4 commodity jobs). Name + rebut the OpenAI-unbundling threat candidly (measured
tone). Entry-automation = enabler of M1 + contributor to M3 (NOT a standalone moat).

### Module 8 — 叙事骨架 (grounded; 含诚实威胁)

**1. 竞争格局:对手不是记账 App,而是正在成形的"AI 财务顾问 / 财务 OS"赛道。** 直接对手是 Origin(最接近:
美国、SEC 注册、卖投资,自称"人人可用的顾问级判断");邻近有跨境理财工具(Richify、PocketSmith 等)与家办
软件(Turoid)。而真正的"现状对手",是多数人今天用电子表格、银行 App、或免费但不可信的通用 AI 凑合。

**2. 必须正视的最大威胁:对话式 AI 正在吃掉"商品化"的那部分。** 2026 年 OpenAI 收购了 Hiro Finance 团队
并接入 Plaid,用对话界面以接近免费的方式提供账户聚合、自动分类、算净值、给洞察。结论很直接:**任何靠这四件
事立身的产品,都会被掏空。我们不回避这一点。**

**3. Vestry 的应对,不是和它拼这四件,而是建在它吃不到的一侧。** 个人理财里真正难被吃掉的,是需要摩擦的
方法论、目标承诺与长期关系。Vestry 的价值正落在这里,而且更深。

**4. 护城河(由强到弱):**
- **(主)专业方法论 + 核验。** Vestry 用专业机构/家办真正在用的方法,在你的账本上做判断,并对每个数字
  核验。这类"流程工程"是公认最难复制的护城河,而且**模型越强越值钱**——这正是"OpenAI 为什么不会顺手做掉
  我们"的正面回答:它能把洞察做成免费,却不会替你持有真账本、不会把专业方法论嵌进你的数据并逐一核验、也
  不会承担无利益冲突的信任定位。
- **(主)拥有真账本 = 系统记录。** Vestry 成为你家庭财务的操作中枢,你全部财务历史都在这里——这是 fintech
  最强的护城河("own the fin",拥有而非租用)。为让这个位置可达,Vestry 把记账摩擦做没了:用日常一句话记
  一笔,系统据你自己的历史自动整理、越用越准。这既是真账本能被普通人采用的前提,也让你越用越离不开。
- **(辅)越用越懂你的画像。** 随使用沉淀的个人理解,使切换成本随时间上升(诚实:这是单人锁定,不是多用户
  网络效应)。
- **(辅)结构性定位。** 跨境/亚洲是美国内核对手跟不过来的;不卖产品、不动钱、当前不持牌,是 Origin 和银行
  抄了会自伤收入、因而改不动的。

**5. 为什么这几家不会直接做掉我们:** OpenAI/大模型——吃商品层,但不会持有你的真账本、不会把专业方法论嵌进
你的数据并核验、不会承担无利益冲突与跨境垂直(个人财务对它们是功能,不是产品);Origin——绑死美国、走聚合
(改真账本是地基级重写)、卖产品(无利益冲突会自伤收入);大银行——单机构视角、利益冲突、慢、是给顾问的
工具而非用户自有。

**6. 收束。** 模型会越来越强、越来越便宜,但这只会让"在你真实账本上、用专业方法、可信地替你判断"这件事
更值钱,而不是更不值钱。Vestry 建的就是这件事。

## Module 9 — Compliance framework & AI safety (financial-access barrier; was M13/14)

[HAVE]
- Safety-by-construction: the LLM never produces a number; it can only quote computed figures.
  Guardian verifies every figure against source before release. Optional second-model critic.
- No fund movement: handles records/calculations/schedules/scenarios; does NOT initiate transfers,
  card payments, or brokerage orders. (Reduces regulatory surface.)
- Human-in-the-loop: all ledger writes are proposal + approval gated.
- Data: dedicated ledger DB per user; AI reads via controlled, logged queries; your books never
  train anyone else's model.
- Decision-support, not regulated advice — avoid "RIA/regulated" claims unless a license exists.

❓GRILL M9:
- What's your compliance posture by market? (HK SFC? US? EU?) Are you positioning as "tooling /
  decision-support" to stay out of licensed-advice scope, and for how long?
- Any plan for SOC2 / data-residency / audit that becomes a B2B enablement barrier later?

---

# PART IV — THE HOW

## Module 10 — Data ingestion strategy (3rd-party API, clearing interfaces, private deployment)

[HAVE]
- Today: manual (type a sentence) + CSV import (admin/CLI Cookie format). Fast entry, seconds.
- Roadmap (landing FAQ): direct bank connections "once we can do them properly in launch markets."
- Infra tailwind: CFPB data rights / open banking standardizing permissioned access (staged 2026).

❓GRILL M10:
- What's the real sequencing? (manual/CSV → aggregator API e.g. Plaid/Finverse/Salt Edge → direct
  bank / clearing → private/on-prem for institutions?) Which markets first?
- Is private deployment a wedge into family offices / wealth firms (the long-term B2B from quick BP)?

## Module 11 — Business model & unit economics (pricing + token-cost control)

[HAVE]
- Subscription only. No commissions, no product upsell, no selling attention/data. Early alpha cohort
  free for life in exchange for brutal feedback.
- Cost structure driver = LLM tokens. Architecture already mitigates: deterministic engines do heavy
  math (not tokens); skills loaded on demand (not always-on context); context compaction; fast model
  for skill discovery; buffered/streamed synthesis.

❓GRILL M11:
- Real pricing plan? (monthly price tiers, target ARPU.) Free tier?
- Your actual/estimated token cost per active user per month, and gross margin target? How does the
  deterministic-core offload change the cost curve vs a pure-LLM competitor?

## Module 12 — Go-to-market (low-cost acquisition of early HNW / seed users)

[HAVE]
- Current: invite-only alpha, onboarded personally, small cohorts; waitlist on landing; "Investor?
  we'll send the deck" footer. HK / Asia founder-market context (family office, cross-border).
- Concierge beta fits the ICP (high-touch, high-complexity users).

❓GRILL M12:
- What are the concrete first 3 channels? (founder-led demos to finance pros? family-office network?
  HK/expat communities? content/thought-leadership?) Which is cheapest and highest-intent for you?
- What proof are you collecting in alpha that becomes the traction slide?

---

# PART V — THE WHO & THE ASK

## Module 13 — Team (why we understand BOTH finance/econ AND AI/tech)

[HAVE]
- Founder: HKU Economics & Finance; currently building AI products at a single family office in HK.
  First-hand view of how high-end wealth management runs AND why it can't serve more people.
- Founder-market fit: lives the cross-border/multi-account complexity; uses the product themselves.

❓GRILL M13:
- Solo or team? Who built the backend agentic system / who built the frontend? Any co-founders,
  early engineers, or advisors? Full-time vs nights/weekends?
- What's the specific proof you can EXECUTE (this repo: ~180 tests, 86 skills, full ledger+agent
  stack — built by whom, over what period)?

## Module 14 — Key assumptions & validation plan (PoC milestones & results)

[HAVE]
- Stage: technical MVP, entering market validation.
- Implemented & demonstrable: real ledger understanding, proactive questioning, quantitative
  analysis, numeric traceability, skills process, long-term personalization (memory).
- Riskiest assumptions to validate: (a) people will trust an AI for real money decisions; (b) they'll
  make Vestry the decision entry point; (c) willingness to pay; (d) retention via flywheel.

❓GRILL M14:
- What have you ACTUALLY validated so far? Any users besides yourself? Any usage data, retention
  signal, qualitative quotes? (Be honest — pre-traction is fine, we'll frame it as PoC.)
- Define the next 2–3 falsifiable milestones (e.g., "N alpha users, X% weekly active, Y said they'd
  pay $Z") that the raise is supposed to buy.

## Module 15 — Financial projections (3–5yr P&L)

[HAVE]
- Inputs needed: pricing, conversion, CAC, token COGS, infra, headcount plan, churn.

❓GRILL M15:
- Do you have any numbers yet, or should I build a labeled bottoms-up model from assumptions (users,
  price, conversion, COGS, burn) with explicit ranges? What headcount do you plan post-raise?
- Target: when do you want to show breakeven vs. growth-stage burn?

## Module 16 — Funding plan, milestones & exit strategy

[HAVE]
- Footer signals investor outreach already; quick BP describes short-term C-side, long-term B-side
  (tax planning, cross-border, family-office, enterprise financial analysis).

❓GRILL M16:
- How much are you raising, at what stage (pre-seed/seed), and what milestone does it buy? Use of
  funds split (eng / GTM / compliance / data)?
- Runway target post-raise? Any exit thesis (strategic acquirers — wealth platforms, neobanks, family-
  office software like Turoid; or long-term independent)? Investors will ask even if it's directional.

---

## Cross-cutting open questions
- Brand/name: "Vestry" — keep? (origin/meaning worth a line in the deck?)
- Geography in the deck: lead with HK/Asia, or global with HK as founder-market fit?
- How much to reveal of the architecture publicly vs keep as trade secret?
