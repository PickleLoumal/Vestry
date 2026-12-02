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

> ✅ RESOLVED (founder correction #7, 2026-06-26 · PROBLEM-grill) — 愿景措辞收紧：
> **"institutional-grade financial judgment, no longer gated by how much you already have."**
> - 「不再是特权」的主语 = (b) 够认真、够复杂、被结构性挡在私行/家办门外的人；**不是**真·人人（与上方 ICP 红线一致，避免 "平权/for everyone" 与定位自相矛盾）。
> - 「AI 带来平权的可能」整句 = why-now，**移 Module 3**，不放进愿景或 problem 层。

### How it delivers that (support layer — credibility, NOT the headline)
Five interlocking subsystems (all implemented in repo) make the above trustworthy and personal:

1. **Deterministic core** — PostgreSQL double-entry ledger (journal entries + signed postings) +
   quant engines: `CashFlowEngine` (runway, shock, bankruptcy prob), `RiskModelEngine` (CVaR, max
   drawdown, stress tests, allocation optimization), `ValuationEngine` (DSCR, amortization, prepay-
   vs-invest NPV/IRR), `ScoringEngine` (burn mean/median/std/MAD/volatility, z-score anomalies,
   liquidity scoring). Multi-currency/FX, credit-card statement cycles, installments, subscriptions,
   budgets, piggy banks, reconciliation.
2. **Probabilistic layer** — framework-free Vestry Loop: session-owned turn coordination →
   request-scoped retrieval → dynamic model/tool loop → deterministic attribution verification →
   finalize. Scout (web/search and market data) + Quant + Strategist capabilities are exposed as
   request-scoped tools, with professional skill playbooks loaded on demand (institutional finance,
   research, investing, personal finance, behavioral/psychology, travel).
3. **Trust layer** — every quant/scout output materializes run-scoped, revisioned evidence; the
   compiler binds atomic answer claims and exact spans to that evidence, and Guardian validates
   quantities, dimensions, source revisions, spans, formulas, and coverage without fuzzy matching;
   an optional asynchronous semantic evaluator measures support without delaying delivery; all ledger mutations are **proposal + human-approval gated** (agent proposes, user
   approves, only then the journal is written).
4. **Personalization flywheel** — curated typed memory (4 types: user_profile, feedback,
   financial_state, playbook) + **Dream** overnight consolidation that maintains a 5-section
   financial profile (cashflow_profile, spending_pattern, risk_constraint_profile,
   goals_upcoming_events, evidence_boundary) under an evidence gate (no source → no profile change) +
   quantified goals with guardrails injected into the agent's reasoning.
5. **Broad product surface** — Chat (WS streaming, visible steps), financial dashboard, Accounts +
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
- Asynchronous semantic attribution checking defaults OFF; deterministic Guardian is always on.
- No native mobile/desktop client in repo (web SPA + CLI). App Store code is only for sub icons.
- Stage = technical MVP entering validation. No proven paid demand yet.

---

# PART I — WHY NOW

## Module 1 — Industry status & user pain (the hook / 引子)

> ✅ RESOLVED (founder, PROBLEM-grill Q1 · 2026-06-26 · 按 YC Hale《How to Pitch Your Startup》/ Seibel《How to Pitch Your Company》) — **M1/M2 重写依据。** 现有 M1/M2 是「五股辫子」（①大众已用 AI ②通用 AI 看不见账本 ③记账 App 记录过去 ④顾问被门槛锁死 ⑤普遍焦虑），按 Hale 标准要收成**一个**可复现的问题。
>
> **① 问题主轴（只有一个，由「结果」统领，三障碍紧跟其后一句带过，不单独领头）：**
> > 财务已经复杂的人，拿不到与其复杂度相称的、持续可信的专业级财务判断。
> - 障碍一 · 成本：请不起家办级的持续判断。
> - 障碍二 · 信任 / 隐私 / 控制权：即使有钱，也不愿把全部财务交给一个真人。（最少被对手讲、最贴合 Vestry 不动钱/不卖产品/隐私姿态；**但需证据**，留待 Q2。）
> - 障碍三 · 自管能力：自己管不了，手边只有会编数字的通用 AI。
> - 注：这是「一个问题 + 三个解释它为何无解的障碍」，**不是**「以上都是」的能力清单（后者是 solution 范围，不是 problem）。
> - 领头方式：由「拿不到相称的判断」这个**结果**领头——成本是 Origin 已在喊的（"reserved for the wealthy"）不差异化；自管难偏 clarity 是入口非核心；信任虽新但需证据，单独领头风险高。
>
> **② 入口 vs 核心（次序，回应 Hale「为什么不直接做 part three」）：**
> - 入口（高频、低门槛）= 跨境/多账户/多币种人群「把财务理清楚」这件最基础的事，现有工具**结构性**做不到（聚合拼不全 / 手动成本高 / 通用 AI 看不见真实账本，依据 M10）。clarity **必须限定在跨境**，否则落进 M8 自己判定会被 OpenAI+Plaid 商品化的那层。
> - 核心（高价值、难复制）= 在理清后的真账本上做家办级判断（= solution 靶心，M4/M8）。
> - 因果链（把入口和核心连上）：看不清完整状况 → 每个决定都在没看清牌面下做 → 需要的不只是看清，是判断。
>
> **③ 分层归位（problem 层只放问题，其余移走）：**
> - 「我现在到底站在哪」单独作核心痛点 → **太抽象，弃用**（同 Hale 枪毙的 "transform the relationship between individuals and information"）。
> - 「AI 让财务平权成为可能」→ why-now，**移 M3**。
> - 「通用 AI 幻觉 / 上下文腐烂 / 无专业能力」→ solution 对照，**移 M4**，不当 problem 主轴。
> - harness / skill / tool 出入参约束 / prompt / research-based → why-us / 机制，归 **M8、M13**；problem 层不写（遵 M0 META-RULE）。
> - 「问题被完美解决」这类结论句 → **删**；problem 层不替投资人下结论（Hale: *"be clear, I will do everything else."*）。
>
> **④ → 已转 Q2 处理（见下）。**

> ✅ RESOLVED (founder, PROBLEM-grill Q2 · 2026-06-26 · 深度网络搜查) — **ICP 证据包，重写时替换现有大众焦虑数据。** 现 M1 用 PwC 59% / Gen Z 85% / 52% 觉得管不好，描述的是被排除人群 → 移走，最多作「大环境」一句带过。三障碍现各有 ICP 专属证据：
>
> **反直觉支点（重写时作为问题的逻辑核心）：复杂 + 富裕 → 更倾向自管，不是更依赖顾问。**
> - Long Angle 2026：57% HNW 自管组合；仅 **14%** 让顾问管理大部分/全部资产；半数对顾问毫无兴趣；原文「净值越高、组合越复杂，自管越普遍」。
> - Moomoo × NUS/HKU 2024（838 名港新投资者）：「与常识相反，越富裕越接受自动化方案，低净值才更偏好真人顾问。」
> - ⇒ ICP 不是「想请顾问但请不起」，而是「即便请得起、也更想自己掌控，却没有工具支撑其复杂度」。诚实边界：$3M+/$5M+ 顶端顾问使用率仍高（BofA 91%）；自管叙事最强的是 mass-affluent / HENRY 这一层（= 你的 ICP）。
>
> **障碍一 · 成本/可及（沿用 M2 + 补充）：** 顾问费均值 ~0.70% AUM（Long Angle 2026）；顾问需求到 2034 +28–34%、产能短缺无法下沉（McKinsey）；家办 ~$100M+ 才划算（M2）。
>
> **障碍二 · 信任/透明/控制权（原零证据，现补齐）：**
> - Avaloq 2025（3,851 名 affluent–UHNW，15 市场含港新）：换顾问原因 **42% 缺乏信任**、37% 缺乏透明；美国「缺乏信任」**60%**（全球最高）。
> - Capgemini 2025（6,510 HNWI，27 市场）：仅 **19% 只用一家机构**；42% 要反复重述目标；仅 17% 觉得建议「无缝贴合」；60% 机构自承缺乏统一客户视图 → **没有单一顾问看得到你全貌**，正面支撑 own-the-ledger。
> - Forbes 2025（$2M+）：仅 1/3 对顾问完全满意。PwC US HNW：46% 计划 12–24 个月内换/加机构（<55 岁更甚）。
> - 隐私/无评判维度（连接「为何转向 AI」）：人们把不愿对真人启齿的财务问题交给 AI——30% 用 chatbot 避免尴尬（千禧 46%/Z 世代 44%），因匿名（33%）、「不会评判我的处境」（27%）（Cyara）。
>
> **障碍三 · 自管难/跨境复杂（楔子证据）：**
> - 跨境者通常 2–3 层账户（本国收入账户 + 多币种 fintech + 当地银行），复杂度是本地用户 2–3 倍：两国重复订阅、每月 €50–200 汇兑费、旧国残留代扣（WhereNext 2026 / FLOW 500+ 账单分析）。
> - Visa 2024（13 市场，6,500 人）：跨境消费者约 **40% 资金分散在多账户**；66% 在找一个「go-to」主账户。
> - 全球持多币种账户者 2025 年底 **>2 亿人**、多币种存款 ~$4.7T（TopMoneyCompare）；美籍叠加 FBAR/FATCA 合规。
> - 跨境理财工具扎堆（FLOW/ExpatFolio/Aequify + M4 的 Richify/PopaDex/Settel）= 痛真实且未被满足的市场信号。
>
> **亚洲楔子（HK 先打，数据支撑）：** Quinlan & Associates × Allfunds「Rich Pickings」2025（$100k+，港新）：93% HK / 85% SG 近两年用过数字财富渠道；74% HK 用 robo（SG 59%）；**52% HK 接受 AI 指导（SG 仅 27%）**；港新合计财富池 ~$7T（到 2026 底）。
>
> **归位提醒（不进 problem 主轴）：** 「已用 AI 问财务（TD 55%）」+「但仅 18% 愿让 AI 自主给建议、71% 更信人类、61% 担心不准、55% 担心隐私、54% 担心问责」→ 属 **why-now（M3）+ solution 对照（M4：正因如此才需 Vestry 核验/人审架构）**。
>
> **数据质量诚实标注：** Long Angle 为自选社区样本（偏年轻自造 HNW），方向性而非普查；顶端财富层顾问使用率仍高，自管叙事限定在 mass-affluent/HENRY；无评判/隐私数据来自消费者 CX 调研，非 HNW 财务专项。

> ✅ RESOLVED (founder, PROBLEM-grill Q3 · 2026-06-26 · 频率/留存) — **留存模型 = (b) 系统记录 + 切换成本 + 长期复利，不谎称日频。**
> - **频率论据接回 ICP（problem 层唯一要建立的频率主张）**：跨境/多账户/多币种/有股权激励的人，一年里「有后果的财务事件」（汇率波动、跨境转账、多司法区税务节点、股权 vesting、闲置外币处置）远多于单一币种工薪族——复杂度把偶发决策的频率推高。**不假装日活。**
> - **留存出处（属 M8 护城河，problem 仅点到为止）**：own-the-ledger 系统记录（全部财务历史 + 记忆在此）= 切换成本型留存；Dream 隔夜画像在用户不打开时也增值（"你回来时它更懂你"，不靠逼你回来）。
> - **主动节奏层（roadmap，归 M6/M8）**：Dream → 演进为更大的 automation/schedule 模块（Dream 为子项目：定时 + 信号积累更新财务画像）；automation 定期产出用户的个人「10-Q / 10-K」（季报/年报）等 → 以推送式周期触点解决"低日频"，而非逼用户回来。
>   - ⚠️ roadmap 标注：当前 Dream = 隔夜 loop、目标再评分为 on-demand，full automation/报告尚未落地 → BP 中作未来路线图，不作现有能力（守 M0 accuracy guardrails + M14）。
>   - ⚠️ Hale 术语关：「10-Q/10-K」对金融素养高的 ICP 成立；面向非金融读者用「个人季报/年报」白话替代。
>   - 节奏建议：偏季/年（贴合"理财 review 实为周/季级"的真实行为）> 周报（阅读疲劳高发）。
> - **不进 problem 主轴**：automation/报告是 solution/roadmap；problem 只建立"ICP 决策频率高 + 需要常驻系统记录"。

> ✅ RESOLVED (founder, PROBLEM-grill Q4 · 2026-06-26 · 岔路口 + 财务代价网搜) — **岔路口定为 (A) B2C 主轴；家办素材降级；问题"代价层"补 7 条可量化财务漏损。**
>
> **岔路口判定（B2C vs B2B）：** 主轴 = **(A) 被结构性挡在私行/家办门外的个人**（HENRY / 准富豪 / 中产以上）。创始人在家办观察到的内部痛点（多轮审批的决策 lag、AI 掉队、想替代人工审计/汇报）属**另一类客户**，**不进 problem 主轴**——降级归位为：① 标杆"连服务现有客户都在过时"的 **why-now 佐证（M3）**；② **founder-market fit（M13**，承接第 1013 行「第一手看清它为什么在结构上服务不了更多人」）；③ **长期 B 端第二曲线（M16 / M10 私有化部署）**。
>
> **叙事修正（堵住逻辑断点）：** 不能说「HENRY 选私行 = 继承私行的内部毛病」——他**进不去**，继承不了进不去的俱乐部的内部痛点（两端是两类客户）。正确框架 = **双重失效**：黄金标杆（私行 / 家办）对够格的人 **(a) 进不去**（access failure = B2C 主轴）；**(b) 就算进去也慢、官僚、AI 掉队**（创始人家办一手观察 = "连标杆都在过时"）。Vestry = 把私行团队级别的**判断**用 AI 直接给到个人，既绕开门槛、也没有那套官僚 lag。**边界：是判断层 / own-the-ledger，不是 discretionary 代客理财**（守牌照与合规线）。正好补上不可能三角的「慢」腿：私行=专业但慢+高门槛，通用 AI=快+低门槛但不专业，Vestry 对个人三者兼得。
>
> **「进不去」之外的财务代价（深度网搜，ICP 专属，作问题的 stakes 层；每条都是"拿不到相称判断"的可量化漏损）：**
> - **① 行为差 · 自管的隐性年损**：Morningstar《Mind the Gap 2025》——投资者 10 年实得 **7.0%** vs 基金 **8.2%**，差 **1.2pp/年 ≈ 吃掉约 15% 总回报**；越频繁交易、波动越大差距越宽。直击障碍三（自管能力）。
> - **② 税务漏损**：TLH tax alpha **0.47%–1.27%/年**（Vanguard，净值越高越大）；日频比月频多 **30bps**、直接指数化多 harvest **3.8x**（JPM）；Range 2025 实测户均 **$4,914**（直接指数化 **$6,764**）税务抵扣。DIY 只在年底手动看一次 → 拿不到这部分。
> - **③ 股权激励陷阱（ICP 高发）**：雇主按 **22%** 预扣 vs 实际 **35–37%** 边际 → $100k RSU 多欠 **~$13k**；ISO 行权持有触发 AMT（行权 1 万股 $5→$50 = $450k spread → 当年欠 **$117k–$126k** 现金，即便没卖）；公司股 >10% 净值 = 集中度风险；错过行权窗 / 持有期 → 优惠税率变普通收入。通用 AI 给不了、顾问年底才看。
> - **④ 跨境 FX 漏损（楔子专属）**：银行跨境转账暗加价 **2–4%**——每月 $3,000 转账（3%）= **每年 >$1,000** 隐性损失且不显示在账单；三层货币风险（赚 A 币 / 投 B 币 / 退休花 C 币）；PFIC 陷阱（非美域基金触发惩罚性税率 + Form 8621）。全球多币种账户持有者 **>2 亿人 / ~$4.7T**。
> - **⑤ 现金拖累**：通胀 **3–4%** vs 现金低息 → 实际负收益；货基趴 **$7.3T**（历史高位）；mass affluent 大量现金趴低息账户、被通胀侵蚀、还按最高边际税率纳税（Money Marketing 明确点这一层）。
> - **⑥ 账户碎片化盲区**：**89%** affluent 用多家机构、**67%** 不愿合并（Janus Henderson 2025）；held-away 资产可达组合 **40%**（Lumenalta）；**60%** 机构自承无统一客户视图（Capgemini）→ 没有任何一方看得到你全貌 → 风险评估不全、税务规划碎、配置次优。正面支撑 own-the-ledger。
> - **⑦ 建议缺口的代价（量化"被排除"）**：受建议的 affluent 10 年后多 **£24,266（+11%）**、just-getting-by 多 **£47,706**（ILC / Unbiased）；FCA 2026 专设 "targeted support" 制度承认缺口；mass affluent（£100k–£250k 收入）仍 **21%** 自评 struggling（Money Marketing）。
> - **⑧ 连自己都看不清自己的钱（支出盲区 + 净值盲区双重，ICP 由"分散"驱动）**：
>   - **A · 支出盲区（现金流侧，反直觉：收入越高越严重）**：scope insensitivity——月入 $200k 时 $50 一笔不再触发警觉，"感知 vs 真实支出"的缺口在**高收入段最大**（Wallie："most high earners genuinely don't know what they spend each month"）；$300k 家庭每周 3 笔无意识 $200 = **$28,800/年**没人记得（Moneyskope）；**40% 月入 $300k–$500k 仍月光**（Goldman Sachs 2025 Retirement Survey）；**52% 的 $100k+ 已转为"用时才管"的被动模式**（PYMNTS，2024 初仅 27%）；订阅自估 $86/月、实际 $219/月（2.5x，42% 仍为没用的付费；CNET 2026 年均 $1,332、$252 纯浪费）。
>   - **B · 净值盲区（资产侧，ICP 专属）**：钱散在多托管方 / 多币种 / LLC / 另类资产（房产、私募、收藏）→ 无单一真相源；**40% 家办至今用 Excel 记净值**（Campden Wealth，无审计轨迹/非实时）；报告季度或年度产出、**拿到即过期**（Eleven Systems）。
>   - **为什么对 Vestry 特别重要**：能解决它的工具（Addepar / Aleta / Masttro / Eton）只存在于家办层 → 正是排除阶梯；个人侧要么没有、要么只有记账 App 的"事后饼图"。**直接支撑 own-the-ledger + ledger-native（M4 差异化 A）**——Vestry 给个人一个把**现金流与净值同时对齐的活模型**，而这在今天要么不存在、要么 $X0 万/年起。
>   - ⚠️ 边界：「不知道钱去哪」全收入段都有，**别滑成大众痛点**；ICP 版本由"分散 / 跨境 / 多实体"驱动，不是"乱花拿铁"。高收入盲区是**行为性**的（scope insensitivity）——可见性必要但不充分，价值在判断层（怎么修留 M4/M8，problem 只立"看不清"）。
>
> **一句话统领（stakes 收口）：** 这些不是"没顾问的不便"，是**每年从 ICP 账户里真实流走的钱**——而 ICP 的跨境 / 多账户 / 股权激励 / 多实体结构，让 ②③④⑥⑧ **同时叠加**，且通用 AI 与年度顾问都接不住。问题的代价因此既可量化又高频，接回 Q3 的"决策频率高"。⑧ 还把问题与 own-the-ledger 解法直接接上（看不清 → 需要活账本，不是事后饼图）。
>
> **⚠️ 归位 / 纪律：**
> - 这 8 条是问题的"代价 / stakes"，**只陈述漏损、不写解法**（怎么修留 M4 / M8）。
> - 数字诚实标注：① 行为差是"投资者整体"非 ICP 专项（方向性引用）；②③ 为美国税制口径，跨境 / 非美需调整；② Range 为单家平台实测样本；④ FX 加价区间随机构与币种差异大；⑧ 支出盲区数据跨全收入段，ICP 版本须由"分散/跨境/多实体"限定。
> - **"那一幕"开篇场景仍待创始人提供真实素材**（见下方 M1 CLOSED 块①；AI 杜撰版已删除，禁止虚构第一手经历）。

> 🟡 M1 结构收口（founder, PROBLEM-grill 收尾 · 2026-06-26）— **四轮结构问题全部 resolve（Q1 主轴 / Q2 ICP 证据 / Q3 频率·留存 / Q4 岔路口·双重失效·8 条代价）；唯「开篇那一幕」待创始人补真实素材，未补前 M1 不算完全 closed。下方旧「五点骨架」(① 大众已用 AI … ⑤ 普遍焦虑) 视为草稿，重写以本块为准。**
>
> **① 开篇那一幕 —— ⚠️ 待创始人提供真实素材，禁止虚构（AI 不得代写第一手经历）：**
> - 此处一度由 AI 杜撰过一段"在家办看着团队建模一个决定、并意识到走出去无人能复现"的第一人称场景——**创始人从未讲过，纯属编造，已删除。** problem 若用第一手场景开篇，必须由创始人本人给真实片段，AI 只做提炼不做发明。
> - 创始人**实际给过的家办素材只有三条**（且均为 B 端/why-now 性质，非 B2C 问题开篇）：① 老牌家办在接 AI、代际理财推高 AI 需求；② 上下层级决策 lag / 多轮审批 / 错过时机；③ 老牌机构与 UHNW 在 AI 浪潮掉队、想替代人工审计与汇报。→ 已按"③ 归位"分流到 M3/M13/M16，不进 M1 主轴。
> - 文档既有的可立 founder-fit **论点**（第 1003 / 1013 行：HKU 经济金融 + 在头部家族的家族办公室工作，第一手看清高端财富如何运转、以及为何结构上服务不了更多人）——这是**论点不是场景**，不要演绎成"那一刻我意识到"式叙事。
> - **两条诚实开篇路线（待创始人选）**：(A) 创始人补一个真实第一手片段（本人作为 ICP 的跨境决策卡壳，或家办里某个具体、可如实复述的画面）；(B) 不用个人轶事，直接以"问题主轴 + ICP 代价"开篇（去画面、不伪造）。
>
> **② 整合后的 M1 最终次序（重写依据，替换旧五点；开篇按上方 (A)/(B) 二选一，未定前留空）：**
> 1. **开篇** → 路线 (A) 创始人真实场景 *或* 路线 (B) 直接由问题主轴切入；**当前未定，不得用杜撰场景填充**。
> 2. **问题主轴（Q1）**：财务已经复杂的人，拿不到与其复杂度相称的、持续可信的专业级判断。三障碍一句带过（成本 / 信任·控制权 / 自管能力），由"结果"领头。
> 3. **ICP 锚定（Q2）**：反直觉支点——复杂 + 富裕 → 更想自己掌控、却没有支撑其复杂度的工具；限定 mass-affluent / HENRY / 跨境（非低资产人群）。
> 4. **代价（Q4，主打 4 条 + 支撑）**：主打 **⑧ 看不清自己的钱（支出 + 净值）**（离解法最近）、**③ 股权激励**、**④ 跨境 FX**（ICP 专属）、**① 行为差**（可量化年损）；②⑤⑥⑦ 作支撑。点明 ICP 结构让多条**同时叠加**。
> 5. **频率（Q3）**：ICP"有后果的财务事件"客观更高频 → 需要常驻的系统记录；留存靠 own-the-ledger 切换成本 + 复利，**不假装日活**（出处归 M8）。
> 6. **收束 = 双重失效（接 M2）**：黄金标杆（私行 / 家办）对够格的人 (a) 进不去、(b) 就算进去也慢且 AI 掉队 → 引出 M2 结构性不平等；预埋 own-the-ledger 解法。
>
> **③ 归位再确认**：家办内部痛点（决策 lag / 审批 / 替代人工审计）= why-now(M3) + founder-fit(M13) + 长期 B 端(M16/M10)，**不进 M1 主轴**。Vestry = 判断层，非代客理财（守牌照线）。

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

### Module 1 — 叙事骨架 (grounded draft, 踏实文风 · 按 PROBLEM-grill Q1–Q4 重写)

> ⚠️ 开篇待定（路线二选一）：(A) 创始人补一段真实第一手片段——本人作为 ICP 的跨境决策卡壳，或家办里一个可如实复述的画面；(B) 不用轶事，直接由问题主轴切入。**当前按路线 (B) 成稿，未填任何杜撰场景**；若日后补 (A)，在第 1 点前插入即可。

**1. 问题主轴：财务已经复杂的人，拿不到与其复杂度相称的、持续可信的专业级财务判断。** 过去十几年，相当一部分人的财务结构从“收入—支出”两条线，变成了多账户、多币种、跨地区，并叠加股权激励、债务、跨境税务与长期目标，彼此牵连。复杂度上来了，与之相称的专业判断却没有跟上——三道障碍同时卡着：请不起家办级的持续判断（成本）；即便请得起，也不愿把全部财务交给一个真人（信任与控制权）；而自己又管不过来，手边只有一个会把数字编得很像样的通用 AI（自管能力）。

**2. 反直觉的 ICP 锚点：越复杂、越富裕，越倾向自己掌控，而不是更依赖顾问。** 通常假设是“有钱就会请顾问”，但数据相反：Long Angle 2026 显示 57% 的高净值人群自管组合，仅 14% 把大部分或全部资产交给顾问，约半数对顾问没有兴趣；Moomoo 联合 NUS/HKU 对 838 名港新投资者的调研同样得出“与常识相反，越富裕越接受自动化方案，低净值才更偏好真人顾问”的结论。所以 Vestry 的目标人群不是“想请顾问却请不起”的人，而是**即便请得起、也更想自己掌控，却没有一个工具能撑住其复杂度**的中产富裕层与 HENRY（高收入未富裕）。诚实边界：在 $3M+/$5M+ 的顶端财富层，顾问使用率仍然很高（BofA 91%）；自管叙事最强、也最被忽视的是 mass-affluent / HENRY 这一层——正是我们的 ICP。（注：Long Angle 为自选社区样本、偏年轻自造 HNW，方向性引用而非普查。）

**3. 代价不是“没顾问的不便”，而是每年从账户里真实流走的钱。** 对这个群体，缺少相称判断的损失是可量化的，且因其结构而叠加：
- **看不清自己的钱（离解法最近，分两层）。** 现金流侧存在反直觉的“额度不敏感”——月入 20 万美元时，一笔 50 美元不再触发警觉，感知与真实支出的缺口在高收入段反而最大；据估算一个 30 万美元家庭每周三笔无意识的 200 美元支出，一年约 2.88 万美元无人记得，40% 月入 30 万–50 万美元的家庭仍处于月光（Goldman Sachs 2025）。净值侧则因钱散在多托管方、多币种、公司实体与另类资产里而没有单一真相源——至今约 40% 的家办仍用 Excel 记净值（Campden Wealth），报告往往拿到即过期。
- **股权激励的税务陷阱（ICP 高发）。** 雇主常按 22% 预扣，而 ICP 的实际边际税率多在 35–37%，一笔 10 万美元 RSU 就可能少缴约 1.3 万美元、到报税季才发现；ISO 行权持有还可能触发 AMT，在没卖出、没现金落袋的情况下当年就欠下一笔税。这类节点通用 AI 给不准、年度顾问又只在年底看一次。
- **跨境汇兑的隐性漏损（楔子专属）。** 银行跨境转账普遍暗加 2–4% 价差——每月转 3,000 美元、按 3% 算，一年就是一千多美元，且不显示在任何账单上；全球持有多币种账户的人 2025 年底已超过 2 亿、合计约 4.7 万亿美元存款。
- **自管的行为差（可量化年损）。** Morningstar《Mind the Gap 2025》显示，投资者十年实得回报约 7.0%，落后于其所投基金的 8.2%，每年约 1.2 个百分点、累计吃掉约 15% 总回报；交易越频繁、波动越大，差距越宽。（此项为“投资者整体”口径、非 ICP 专项，方向性引用。）

  这些之外还有税务漏损（未做税损收割，Vanguard 估其每年价值 0.47%–1.27%）、现金拖累（约 7.3 万亿美元货基趴在低息账户、被通胀侵蚀）、账户碎片化（89% 的富裕人群用多家机构、67% 不愿合并，60% 的机构自承没有统一客户视图）、以及建议缺口本身的代价（受过专业建议的人十年后资产约高出 11%）。**关键在于：ICP 的跨境 / 多账户 / 股权激励 / 多实体结构，让上面几条同时叠加，而通用 AI 与年度顾问都接不住。**（②③ 为美国税制口径，跨境 / 非美须调整；FX 加价随机构与币种差异较大；支出盲区数据跨全收入段，此处按“分散 / 跨境 / 多实体”限定到 ICP。）

**4. 这些决定还更频繁。** 单一币种的工薪族，一年里“有后果的财务事件”屈指可数；而跨境、多账户、有股权激励的人，汇率波动、跨境转账、多司法区的税务节点、股权 vesting、闲置外币的处置……一年里要做的有后果的决定明显更多。复杂度把偶发决策的频率推高，也意味着他们需要的不是偶尔一问，而是一个能常驻、随时间记住其全部情况的系统记录——这一点我们不夸大成“日活”。

**收束（接 Module 2）：能给出相称判断的“黄金标杆”，对够格的人却是双重失效的。** 私行与家族办公室是这套判断的标杆，但对财务已经够复杂、却还没到顶端财富的人，它 (a) 根本进不去——资产门槛把他们挡在外面；(b) 就算进去，也常常慢、层层审批、且在这一轮 AI 浪潮里明显掉队。下一节（Module 2）说明这道门槛为什么是结构性的、而非机构不愿意。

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

### Module 2 — 叙事骨架（校准去火版）

**1. 谁能得到持续的财务判断，取决于他已经有多少钱。** 真人顾问能提供有价值的判断——有顾问的人对家庭财务的信心明显更高（94% 对 83%）。但高水平判断的通道，长期被一道资产门槛死死卡住。在缺乏专业工具与判断支持时，面对复杂的财务决策，处于这一阶层的人群往往只能依靠零散的经验进行试错。在资产积累的关键时期，这种“试错”往往伴随着高昂的隐性决策成本。

**2. 门槛的根源是成本结构，而非机构意愿。** 服务一个客户主要消耗真人时间，成本极高：美国受托客户年均服务成本达 10,000 美元，英国也在 1,500 至 4,000 英镑之间。因为成本无法随规模摊薄，机构必须设置资产底线。 Kitces 记录过一家顾问公司直接将门槛从 10 万美元提到 30 万美元的案例，理由极其直白——“服务这些客户在亏钱”。

**3. 于是形成了一条清晰的排除阶梯。** 入门私行 50 万–100 万美元，高端私行 500 万美元起。而最完整的服务——一个能替你“做决策前多情景建模、全账本实时监控、将愿望量化为带护栏的计划、并运行专业 playbooks”的单一家族办公室，运营成本高达年均 300 万美元，通常只有 1 亿美元资产以上的家庭才请得起。判断的质量越高，门槛越高，最完整的一版长期是极少数人的特权。

**4. 被挡在门外的，是一个规模巨大的高价值群体。** 在英国，2026 年有 1,460 万名拥有一定积累的成年人，面临“想要专业财务判断、却因资产达不到门槛而无处可请”的尴尬处境（即监管所称的‘建议缺口’）。美国则有约 90% 的家庭得不到任何专业财务建议。

**5. 真正的空白在中间：他们更倾向于“自管”，却缺乏工具支持。**
我们关注的不是尚无基本理财习惯的低资产人群，而是财务已经变复杂的中产富裕层与 HENRY（高收入未富裕）。这个群体面临着独特的**双重失效**：
- **反直觉的真相：** 他们即使有钱，也更倾向于“自己掌控 Ledger”而非完全托付给真人顾问（Long Angle 2026：57% 的 HNW 倾向自管，换顾问的首要原因是 42% 的不信任与不透明）。此外，因为 60% 的金融机构缺乏统一的客户视图，没有任何一个真人顾问能看清他们分散在多国、多账户的资产全貌。
- **工具的失效：** 他们选择自管，但当需要处理分散的跨境账目、复杂的股权激励（如 RSU/ISO）纳税节点、或是多实体资产的汇总量化时，现有的工具并不能给出与其复杂度相匹配的支持。记账软件往往只能流于事后的账目汇总，而通用 AI 则极易在关键数字上产生幻觉。

**收束（接 Module 3）：** 这一局面的核心症结在于交付机制——只要专业财务判断依然绑定在一对一的人力交付上，服务成本的底线就无法降低，排除阶梯就无法被打破。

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

### Module 3 — 叙事骨架

**1. 推理能力的质变：从“会聊天的通用助手”到“可受约束的专业执行体”。**
过去一年，大模型跨越了单步对话的局限，具备了可靠执行多步骤、复杂财务推理的能力。结合高精度的自主代理编排框架，系统可以自主执行（“调取账本数据 -> 检索最新税率与市场数据 -> 驱动确定性数学引擎计算 -> 对抗式自我审计核对”）一整套连续的专业工作流。对财务这样对容错率要求极高的应用场景，这标志着 AI 终于可以围绕真实、严谨的账本数据提供具备逻辑自洽的决策支持，而非即兴的感性聊天。

**2. 推理成本的下降：同等智能的获取成本每年下降约一个数量级。**
达到相同能力水平的智能推理成本正在以每年约 10 倍的速度优化（a16z 称之为 “LLMflation”）。例如，GPT-4 级别的推理成本已从早期每百万 Token 约 60 美元降至如今的 0.40 美元。这意味着：两年前，让 AI 实时解析一个家庭一整年的复杂复式账目、提取上千个财务事实、并进行一系列专业调度与分析，单次调用的 API 成本可能高达数十美元，在个人订阅制商业模式下完全不可行；而今天，同等智能的计算开销已降至美分级，使大众化、高频次的专业财务判断变得在经济上完全可行。

**3. 双重拐点交汇，打破了 Module 2 中真人服务的成本底线。**
真人财务顾问的服务瓶颈在于其时间无法被软件化复制，成本始终居高不下；而以 AI 代理为交付机制，其计算与推理的边际成本趋近于零。这使得决策前多情景建模、全账本监控、愿望量化与专业 playbooks 这“家办四件事”，第一次能够以极低的软件订阅成本交付给更广泛的自管中产人群，完成了交付方式上的实质性跨越。

**4. 行业先声已在验证这一方向，但尚未覆盖用户侧的“主权账本”。**
摩根士丹利的内部 AI 助手在其顾问团队中的采用率已达 98%，花旗也推出了面向内部投顾的 AskWealth。但这证明的是：金融机构正在加速用 AI 提升**真人顾问**的产能，而非直接赋能用户。这些工具依然是封闭在单一银行内部、以机构资产销售为导向的 productivity tools。面向用户本人、跨机构、以个人主权 Ledger 为中心的个人财务智能，依然是行业空白。

**5. 预埋壁垒：模型泛化是 Timing，流程与核验工程才是 Moat（接 Module 8）。**
底层模型能力的普及和降价是让这件事在今天“能做”且“做得到”的客观时机；但大模型本身并不能直接解决金融的绝对准确性。任何企业都能够接入同样的开源或闭源大模型，但真正构成商业壁垒、也是最难被复制的部分，是如何在底层复式账本之上，建立起一套高容错、可核验、天生合规的流程工程。这才是 Vestry 的重点，我们将在 Module 8 展开。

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

### Module 4 — 叙事骨架

**1. 一句话定位。** Vestry 是一款面向高收入人群的 AI 私人财务办公室，基于用户自有的真实账本，运行专业级财务决策与规划。

**2. 真正的核心：把专业级的财务方法，可靠地应用之中。** 大多数产品到“看清数字 + 简单对话”为止。Vestry 的不同，在于它处理财务问题时，依据的是专业机构的分析方法与判断标准，而非大模型的即兴发挥。同一个问题，它给出的不是一句“听起来合理”的感性建议，而是一份经得起专业推敲、可以让用户据此做决定的分析报告。Vestry以严谨学术研究为基础指导LLM的所有行为，这套专有的专业方法体系，是 Vestry 的价值核心。

**3. 账本是地基，不是卖点——但地基必须是真的。**
对高收入和跨境家庭而言，记账的唯一价值并非统计日常琐事（例如记一笔咖啡钱），而是为了获得 100% 准确、随时可作决策支持的“真实家庭账本”。当你面临买房决策、子女国际教育金规划、或是跨国资产配置等高成本、长周期的重大决定时，这个账本就是你的“动态决策沙盒”。如果没有真实、动态对齐的自有账本做底座，大模型跑出来的任何决策模拟，都只是空中楼阁的数字幻觉。为了将录入摩擦降至最低，Vestry 打造了极简的记账体验，让家庭在最低日常摩擦下，始终拥有一张准确、随时可跑模拟的财务决策活底牌。

**4. 市场楔子（B）：跨境 / 亚洲。** 同样的能力，先打一个被现有欧美玩家忽视的特定市场。美国的主流理财 App 几乎完全锁死在北美本土的 Plaid 接口和税制，仅将跨境或多币种等国际化需求作为边角点缀。Vestry 原生支持 170+ 种货币与历史真实汇率，首先服务香港、新加坡等亚洲金融枢纽的跨境 HENRY（高收入未富裕）与数字化中产群体。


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
- The "watch the team work" flow: ledger queries, web searches, skill loads streamed live; the final
  typed answer and claim-evidence graph ship only after deterministic Guardian validation.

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

**4. SOM(香港 + 新加坡,3–5 年)。** 港新可触达的数字化中产富裕/HENRY 约 **100 万人**(港 25–44 岁
在职 141 万、新富裕 164 万,取其中数字化、跨境、双语子集);保守渗透 1–3% = **1–3 万付费用户**,按
\$120/年 ≈ **\$1.2–3.6M ARR**。即便三项假设同时取悲观端,SOM 仍在百万美元 ARR 量级——足以支撑 seed→A。

**5. 扩张路径。** 港新 → 更广亚洲数字化中产富裕 → 全球跨境/外派 HENRY,每一步复用同一套跨境账本能力。

**6. 诚实标注。** 以上为"基于明确假设 + 区间"的测算;WTP 与渗透率是最大不确定项,将在 alpha 阶段做成可
验证里程碑(接 M14)。完整方法、来源与敏感性见《市场测算》文档。

### 仍可由创始人覆盖(覆盖后重算全表)
1. 精确定义与可触达人数(默认 ~100 万)。 2. ARPU/定价(默认 \$120/年)。 3. 3–5 年渗透率(默认 1–3%)。
4. deck 地理框:(a) 港/亚洲为主轴 ←默认 / (b) 全球叙事 + 亚洲。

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
- **(主)专业方法论 + 核验（流程工程）。**
  大模型能把通用的财务分类、净值汇总和基础洞察做成免费，但它无法解决高净值/中产富裕家庭真正面临的复杂财务决策。Vestry 的核心壁垒在于**将机构级/家办级的专业方法论，通过确定性的流程工程（Process Engineering）固化为软件内核，并对 AI 产出的每一个数字进行严谨核验。**

  1. **机构级专业方法论的软件化落地：**
     - **负债驱动的现金流阶梯估值（LDI/ALM）：** 告别市面上将多重目标粗暴简化为“单一时间节点 bullet target”的零售理财做法。Vestry 引入目标导向财富管理（GBWM）标准，将家庭目标（如：2026-2038 港币计价的 K-12 国际学校学费，与 2034-2044 美元/英镑计价的英美大学费用）拆解为**多期限、多币种的 dated liability stream（负债流）**。对每一笔现金流在各自的期限上独立折现，计算出真正诚实的资金充裕率（Funded Ratio = 资产 ÷ 负债现值）。
     - **目标细分的动态下滑轨道（Goal-Segmented Glide Path）：** 针对不同期限的负债流，独立匹配资产下滑轨道（如入学前 13 年配置 85% 权益，临近入学 de-risk 至 18% 权益/现金）。在临近支付期（0-5年）采用**持有至到期的债券/票据进行现金流匹配（Cash-flow Matching）**，中远期采用**久期匹配（Duration Matching）**，彻底规避债券基金在利率波动时的资本损失风险，并天然对冲汇率风险（如通过美元资产对冲港币/美元负债，通过英镑资产对冲英国学费负债）。
     - **精算级现金流图计算（Actuarial Graph Computing）与凸优化：** 固化 `Cashflower` 等精算计算引擎，模型化家庭复杂的资金瀑布流（Waterfall flows，如“偿还房贷 -> 补足紧急准备金 -> 动态平衡定投 S&P 500”），这是传统 Excel 或通用 AI 无法动态处理的。未来将引入 `Riskfolio-Lib` 进行**凸优化（Convex Optimization）**，以最小化条件条件回撤（CDaR）为目标进行资产配置。
     - **多维度的可行性与保障模型：** 引入人力资本模型（Human Capital, Ibbotson-Chen）评估家庭未来收入现金流；引入基于 DIME/HLV（人性价值法）精确计量的**人寿与失能保障缺口模型**，确保即便家庭经济支柱发生意外，教育/养老目标依然能通过保险保障足额兑现。
     - **动态调整与行为护栏（Funded-Ratio Guardrails）：** 引入精细化的 funded-ratio 动态调整带（如 Guyton-Klinger 规则），当充裕率偏离安全区间时，自动触发“提高储蓄率/微调弹性教育支出”或“锁定收益/降低轨道风险”的确定性决策建议。

  2. **零信任的核验与安全架构（The Harness）：**
     - **双核架构（Dual-Core）：** 确定性的 headless 双核账本（Core A）确保 100% 数据完整性；概率性的大模型（Core B）只负责推理和意图识别，**严禁大模型直接进行数学计算或凭空产生数字**。
     - **确定性归因审计（Guardian Layer）：** 每一个可验证声明都绑定到运行级、版本化证据；Guardian 严格核验实体、时间、币种、单位、数值身份、来源定位、公式输入与 answer span。系统不再用 `claim ≈ fact` 容差猜测归因，契约不完整时直接拒绝交付。
     - **数据主权与隐私脱敏：** 采用 Microsoft Presidio 等脱敏管道对敏感 PII（个人身份信息）进行本地红线拦截，确保高净值用户的真实账本数据绝不泄露给公有云大模型用于训练。

  **为什么这是最难复制的护城河？**
  这种“流程工程”和专业方法论的深度整合，是通用大模型无法通过简单 Prompt 顺手做掉的。**大模型越强、推理成本越低，Vestry 的这套“脚手架（Harness）”和专业方法论库就越有价值**，因为更强的模型能够更完美、更低成本地执行这些复杂的、精算级的多步骤专业工作流。这正是“OpenAI 为什么不会顺手做掉我们”的正面回答。

  3. **学术研究底座与研发闭环（The Academic & Research Base）：**
     - **拒绝经验主义与黑盒直觉：** 竞品（如 YNAB 或 Origin）的底层逻辑大多建立在简单的经验法则（如 50/30/20）或粗糙的财务计算器上。Vestry 的每一个核心功能和算法，都有一篇严谨的、可证伪的学术研究论文（Research Paper）作为底层支撑。
     - **学术级方法论的软件编译器：**
       - 我们的《预算拟合框架研究》（`Beyond Static Budget Rules`）系统性地融合了行为经济学（Thaler 心理账户、Laibson 时间不一致性）、认知心理学（Mullainathan & Shafir 稀缺与带宽理论）以及高频现金流统计学（JPMCI 波动率数据），论证了“预算的正确性取决于用户上下文，而非方法本身”，并据此设计了多维度的动态拟合算法与无摩擦的 `ToolPermissionCard`。
       - 我们的《多期限教育基金精算研究》（`Modeling a Multi-Horizon Household Education-Funding Goal`）则融合了 Merton 生命周期理论、Das-Markowitz-Scheid-Statman 目标效率理论、Redington 免疫理论以及 Sharpe-Tint 盈余优化模型，彻底推翻了传统理财软件的单节点 bullet target 估值，实现了多期限、多币种的负债驱动投资（LDI）与下滑轨道蒙特卡洛引擎。
     - **研发与产品的闭环飞轮：** 我们的学术研究不是静态的营销白皮书，而是**指导软件工程的“研发蓝图”**。我们在 `docs/research/` 下沉淀的每一项研究，都直接编译为 `vestry/runtime/skills/` 下的确定性代码和前端的 `EducationMethodology.tsx` 交互组件。我们将这些深度方法论脱敏后，通过**公开学术研发博客（Research Blog）**和融资 Data Room 开放给公众与投资人。这种极度透明且严谨的学术底座，在 HENRY 和高净值人群中建立了无可替代的“专业信任（Professional Trust）”。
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

[HAVE — fresh 2026 regulatory research, sourced]

**监管顺风（advice/guidance 边界正在被官方打开）：**
- 英国 FCA「Targeted Support」：源自 HMT + FCA 联合的 Advice Guidance Boundary Review，宗旨是
  解决 advice gap（普通人得不到财务帮助）。最终规则 2026-02-26 落定、**2026-04-06 生效**（COBS 9B），
  首次以受规管活动形式，允许机构对“具有共同特征的人群”给出现成建议（ready-made suggestions），
  **无需完整个人尽调**。FCA 另在 2026 Q1 进一步简化投顾规则。→ 监管在为这种产品形态修一条合法车道。

**AI 安全 = 准入壁垒（监管收紧会清场）：**
- 欧盟 AI Act：将“评估自然人信用 / 人寿健康险定价”的 AI 列为高风险（Annex III 5(b)(c)），强制
  风险管理、数据治理、技术文档、全程可审计日志、透明可解释、人类监督可推翻、准确稳健（Art.9–15；
  高风险义务 2026/8 起陆续生效）。
- 诚实边界：Vestry 当前不做信用评分/保险定价，这套高风险义务当前不直接适用；但监管方向已明确——
  触碰普通人财务的 AI 终将被要求“可审计、可解释、人类可推翻、数字不能瞎编”。Vestry 架构天生达标，
  GPT 套壳竞品过不了这关 → 监管收紧反而追认我们这套架构、淘汰浅层对手。

✅ RESOLVED (founder): 长期牌照战略 = **先纯工具零牌照起量、未来把 targeted-support/简化投顾类资质做成
后来者必须翻越的双重墙（合规资质 + 已达标的可审计架构）**。BP 中**坦诚写明** advice/guidance 边界
风险并给缓释。叙事锚点 = **FCA 为全球风向标 + EU AI Act 佐证，港/新以“纯工具”合规切入**。

### Module 9 — 叙事骨架 (grounded; 从“防守”升级为“顺风 + 壁垒”)

**1. 监管时机：那条“中间车道”刚刚被官方开通（接 M3「为什么是现在」）。**
全球监管的共识不是“管死 AI 理财”，而是承认一个事实：绝大多数普通人，既请不起持牌顾问，又不该只能
靠社交媒体和免费通用 AI 凑合——这就是 advice gap。英国 FCA 在 2026 年 4 月正式落地的「Targeted
Support」，首次以法律形式允许机构对“具有共同特征的人群”给出现成建议而无需完整尽调，专门用来填补这条
鸿沟。这与我们 M2 的论点完全重合，且由监管亲口背书。**监管不是我们的敌人，它正在为 Vestry 这种形态
修一条合法车道。**

**2. 当前合规定位：非持牌的“财务决策支持工具”，站在线下、稳健起量。**
   - **红线与边界**：不碰钱、不代客操作、不卖产品、不荐具体标的（no specific tickers），不发起任何
     资金划转、卡支付或券商下单。
   - **合规安全区**：聚焦家庭资产负债表建模、多期限/多币种负债流折现（LDI/ALM）、下滑轨道、保险与
     失能保障缺口精算、可行性与可持续储蓄率分析——在港、新及欧美均属“财务数学与决策支持工具”，不落入
     受规管投资顾问范畴，从而以零牌照在滩头市场快速起量、规避前期监管成本。
   - **天然信任**：不卖产品、不收佣金/产品分成（no conflict of interest），纯订阅，天然站在用户一侧。

**3. AI 安全设计：不是成本项，而是准入壁垒（监管越严，我们越值钱）。**
   监管的方向已经清楚——任何触碰普通人财务的 AI，终将被要求可审计、可解释、人类可推翻、数字不能瞎编
   （欧盟 AI Act 对金融场景高风险 AI 的要求即是先声）。Vestry 把这些要求**从第一天就硬编码进了架构**：
   - **大模型不产生数字**：大模型（Core B）只做意图识别与推理，所有数字由确定性精算/优化引擎（Core A）
     算出，AI 只能“引用”不能“发明”→ 天生满足准确性 / 无幻觉要求。
   - **确定性归因核验（Guardian Layer）**：每个可验证声明都经 claim/span/evidence/formula 图核验，
     币种、单位、时间、实体、来源版本和派生输入必须严格一致 → 天生满足可审计 / 可解释。
   - **人机协同（Human-in-the-Loop）**：所有账本写入走“提案-审批”卡片（ToolPermissionCard），用户手动
     确认，AI 无自主写入或改史权限 → 天生满足人类可推翻。
   - 结论：当监管收紧时，它**淘汰的是 GPT 套壳的浅层竞品**（过不了审计/可解释关），反而**追认了 Vestry
     这套“贵”架构**——把合规从成本变成壁垒。

**4. 数据主权与隐私：本地优先 + 红线脱敏，把信任做成可证明的工程。**
   - **本地优先（Local-First）**：主账本数据默认存于用户本地/私有沙盒/个人云，高净值用户对敏感数据有
     绝对控制权。
   - **红线脱敏（PII Masking）**：调用公有云大模型前，本地脱敏管道（如 Microsoft Presidio）拦截姓名、
     账号、交易对手等 PII，大模型只看到脱敏上下文；用户账本绝不训练他人模型。
   - **B2B 专有云**：为家办/高端财富机构提供完全私有化/专有云部署，作为机构采购的天然合规与安全壁垒。

**5. 长期战略：把“不持牌”的灵活，演进为“持牌资质 + 已达标架构”的双重墙。**
   早期以纯工具、零牌照在港/新滩头快速起量；中期在核心市场主动申请 targeted-support / 简化投顾类资质。
   届时后来者要追上 Vestry，必须**同时**翻越两堵墙：拿到同等合规资质，且补齐一套已经过验证的可审计、
   可核验、人类可监督的架构——而后者不是申请一张牌照能买到的。

**6. 坦诚的风险与缓释（投资人会因坦诚而加分）。**
   - **关键风险**：advice / guidance 的边界本身是模糊的；当 Vestry 给出越来越具体的“建议”（如“提高
     供款 / 调整下滑轨道”）时，在某些司法区可能被认定触及受规管建议。
   - **缓释**：(i) 红线设计——建议停留在方法论与分层结构、不挂具体产品/标的；(ii) 按市场分级——不同
     司法区采用不同的“工具 vs 建议”边界；(iii) 备好法律意见与可演进路径——一旦某市场要求资质，我们的
     架构与产品形态可平滑升级为 targeted-support / 简化投顾，而非推倒重来。完整风险登记见 M14。

---

# PART IV — THE HOW

## Module 10 — Data ingestion strategy (3rd-party API, clearing interfaces, private deployment)

[HAVE — fresh 2026 data-access research, sourced]

**滩头市场的聚合现状（自动直连是“残缺”的）：**
- 新加坡 SGFinDex：MAS + GovTech 政府主导、基于 Singpass，接入 15+ 机构（DBS/OCBC/UOB/HSBC/Citi/
  SCB/Maybank/SGX CDP + 7 家保险）+ CPF/HDB/IRAS；约 15 万用户、29 万账户。**但按月同步、偏余额快照、
  需 Singpass、交易颗粒度有限。**
- 香港 HKMA Open API：账户信息（Phase III）/ 交易（Phase IV）仍在推进，**银行自愿、无强制、各行进度
  不一** → 无成熟强制聚合轨道。
- 聚合商：Finverse（HK 总部、APAC 专精、覆盖港/新主流银行）；Plaid（机构数最多但偏北美/欧洲，亚洲
  银行覆盖弱）；Salt Edge（73 国、偏欧洲）。**没有任何单一聚合商能覆盖一个跨境家庭的全部资产。**

✅ RESOLVED (founder): (1) **通用录入（一句话→结构化入账 + 自动整理）= 永久地基；聚合 = 便利加速层**，
非地基。(2) **当前刻意暂不接任何聚合**，先把通用录入 + CSV 体验打磨到极致（这是定力，不是缺口）。
(3) 私有化/专有云部署 = **长期期权**，BP 里埋一句、不展开（不分散 C 端焦点）。

### Module 10 — 叙事骨架 (grounded; 在割裂市场用对的方式接入)

**1. 接入问题的真相：对跨境人群，自动直连本来就给不出完整账本。** Vestry 的目标用户是跨境、多司法区、
多币种的富裕/HENRY 人群。而现实是：香港的开放银行自愿且不成熟、新加坡 SGFinDex 虽干净却是政府门控的
月度余额快照、各家聚合商各自只覆盖一部分地区——**没有任何一种自动连接，能为这种人拼出完整的财务全貌。**
美国对手靠 Plaid 一键直连的打法，在这里根本不成立。

**2. 我们的内核：唯一一种“放之四海皆准”的接入方式——无摩擦的通用录入。** 用户用日常一句话记一笔，系统
据其自身历史自动归类、补全、生成结构化账目，并以“提案-审批”卡片确认。这是**跨所有司法区、所有资产类型
（现金、卡、跨境账户、私募/另类、保单、债券…）都成立的唯一方法**，也是把“真账本”这件事在跨境场景下变得
可达的关键。它不是等待银行直连前的权宜之计——它是地基。

**3. 当前的刻意取舍：先把地基做到最好，而不是急着铺管道。** 我们选择在现阶段集中把通用录入与 CSV 导入的
体验打磨到极致（秒级、低摩擦、越用越准），而非过早接入一堆覆盖残缺的聚合 API。原因很简单：在我们的滩头，
聚合给不出全貌，而录入体验是用户每天都要碰、且我们能 100% 掌控的护城河。

**4. 路线图：聚合是“加速层”，按市场分层叠加（在体验成熟后）。** 当通用录入体验足够好，我们再把聚合作为
便利层逐步叠上：APAC（Finverse 类）覆盖港/新银行、SGFinDex（经 Singpass）一次性带下新加坡主流银行与
CPF/税务、Plaid/Salt Edge 覆盖跨境用户在美/欧持有的资产。每接一条轨道都只是“少打几个字”，而不改变
“账本归用户所有、录入随时可手动兜底”的内核。开放银行/数据权在各市场的推进（如 SG 政府轨道、HK 渐进式
Open API）是顺风，但我们不把命运押在它身上。

**5. 长期期权：私有化/专有云部署面向家办与财富机构（B2B2C，期权而非当下重心）。** 我们的架构支持完全
私有化部署，未来可作为家族办公室、高端财富机构的安全合规方案与潜在分销入口；当前阶段全力打 C 端跨境
富裕人群，此项仅作为长期可选路径标注（详见 M11 商业模式与 M8 护城河）。

**6. 把“弱点质疑”正面翻转。** 若被问“你没有 Plaid 那种银行直连是不是短板”——正面回答：对跨境人群，
自动直连给不出完整账本；Vestry 的通用录入是唯一能拼出全貌的接入方式，聚合只是叠加的便利层。我们解决的
是别人绕不开、却被结构性回避的“跨境接入”这道真问题。

## Module 11 — Business model & unit economics (pricing + token-cost control)

[HAVE]
- Subscription only. No commissions, no product upsell, no selling attention/data → no conflict of
  interest (ties to M4 axis-4 + M9 trust posture). Early alpha cohort free for life in exchange for
  brutal feedback (excluded from the paid model).

✅ RESOLVED (founder, M11 grill):
- **定价结构** = 主力 **Pro 订阅** + **限时全功能试用**（14–30 天）获客；**无永久免费层**（agentic 查询
  烧 token，永久免费层会成本失血）。早期 alpha 终身免费仅换反馈。
- **价位** = **$15–25/月（≈ $180–300/年）工作区间**；精确价位与真实付费意愿**不现在锁死**，做成
  alpha 可验证里程碑（接 M14）。高端/跨境家庭 Premium 层 + B2B 私有化均为 **ARPU 上行选项**，BP 里
  一句带过、不展开（接 M10 私有化期权）。
- **毛利** = 暂无精测数据，按**标注假设**建模：成熟期目标 **80%+（SaaS 级）**，早期因 agentic token
  较低（~60–70%），随规模与 LLMflation 改善。工作假设单活跃用户月推理成本个位数美元（~$2–4）。
- **成本叙事的任务 = 拆弹，不是卖点。** 这段只回答"AI 产品的推理 COGS 会不会随规模吃掉订阅毛利、变成
  结构性负毛利生意"。**删掉**"按需加载技能 / 上下文压缩"这类工程常识（不是产品特性，懂行投资人会看穿）。
  确定性内核**首先是信任**（数字不瞎编，M8/M9 已用），**附带**降低把计算压给大模型的开销 → 仅一句带过，
  不当毛利主线、不踩架构机制。

### Module 11 — 叙事骨架 (grounded; 订阅制 + 单体经济拆弹)

**1. 收入模式：纯订阅，单一来源，天然无利益冲突。** Vestry 只靠用户订阅赚钱——不收佣金、不卖任何金融
产品、不做产品分成、不变卖用户注意力或数据。收入与"用户做出更好的财务判断"完全对齐，没有"推荐你买什么"
的动机（与 M4 第四条边界、M9 信任姿态一脉相承）。

**2. 定价：一条 Pro 主线，靠限时试用获客，不养永久免费层。** 主力是 Pro 订阅，工作区间 **$15–25/月
（约 $180–300/年）**——对标 Origin/Monarch 的 $99/年但更高端、面向跨境复杂度更高的人群。获客用
**14–30 天全功能试用**：让用户先在自己的真实账本上体验到价值，再转付费。**刻意不设永久免费层**——agentic
查询每次都消耗推理成本，永久免费层会从源头造成 token 失血，也会吸引非目标的低意愿用户。早期 alpha 仅以
"终身免费换深度反馈"运行，不计入付费模型。精确价位与真实付费意愿是当前最大不确定项，将在 alpha 做成可
验证里程碑（接 M14）。高端/跨境家庭 Premium 层、以及面向家办的 B2B 私有化部署（接 M10），都是 ARPU 上行
与第二曲线的**选项**，当前不展开。

**3. 单体经济：这段要回答的，是"推理成本会不会随规模吃掉毛利"。** 这是所有"套大模型"产品都要正面回答的
问题——经典 SaaS 边际成本近零，而 agentic 产品每次查询都在烧 token。Vestry 的回答有三条站得住的论据：
   - **ARPU 远大于单用户推理成本。** Pro 年费 $180–300（月 $15–25），而单个活跃用户的月推理成本在个位数
     美元量级——覆盖是数倍关系，不是擦边。这是毛利能成立的主论据。
   - **成本曲线向下，且不靠我们努力。** 达到同等智能的推理价每年下降约一个数量级（LLMflation，见 M3，
     有据）。时间站在毛利这边：今天偏紧的单体经济，会随模型持续降价自动改善。
   - **结构上不养"免费白嫖者"。** 试用→订阅、无永久免费层，从源头掐掉了 agentic 产品最常见的免费层
     token 失血。
   据此建模：成熟期毛利目标 **80%+（SaaS 级）**，早期因 agentic 负载偏重而较低（约 60–70%），随规模摊薄
   与推理降价收敛到目标区间。（确定性内核首先是为了"数字不瞎编"的可信，附带也降低了把计算压给大模型的
   开销——但这是副产物，不是毛利的主线。）

**4. 诚实标注。** 上述定价、毛利与 token 成本均为**基于明确假设的工作区间**，不是已验证的实测值。其中
付费意愿（WTP）与转化率是最大不确定项，将在 alpha 阶段做成可证伪的里程碑（接 M14），并据此重算 M15 的
3–5 年 P&L。

## Module 12 — Go-to-market (low-cost acquisition of early HNW / seed users)

[HAVE]
- Current: invite-only alpha, onboarded personally, small cohorts; waitlist on landing; "Investor?
  we'll send the deck" footer. HK / Asia founder-market context (family office, cross-border).
- Concierge beta fits the ICP (high-touch, high-complexity users).

✅ RESOLVED (founder, M12 grill):
- **前三渠道（优先级）** = ① 创始人主导的 concierge 高触达（金融圈 / 家办人脉）；② 港/亚洲跨境理财社区；
  ③ 内容 / 思想领导力（research blog，复用 M8 学术底座做低成本高信任入口）。
- **alpha 收集的证据（→ 未来 traction slide）** = 质化为主 + 关键行为信号：深度访谈引述、"是否把 Vestry
  当决策入口"、周活留存、口头付费承诺；样本小但真实，接 M14 做成可验证里程碑。
- 注意（接 M7 caveat）：HK 外派人口 2020 后降 ~35–40%，**不靠"HK expats"叙事**；框定为"亚洲枢纽
  （港 + 新 + …）数字化跨境中产富裕"。

### Module 12 — 叙事骨架 (grounded; 高触达起步 → 内容/口碑规模化)

**1. 阶段化打法：concierge alpha → 口碑/社区 beta → 内容驱动规模化。** 当前处于 concierge alpha——
邀请制、创始人亲自 onboard、小批量。早期目标不是冲量，而是在真实账本上打磨产品、拿深度反馈、攒下可信的
早期案例与信任。

**2. 前三个获客渠道，按优先级：**
   - **① 创始人主导的 concierge 高触达（金融圈 / 家办人脉）。** 创始人身处 HK 家办、本就置身跨境复杂财务
     的人群中。这是**最高意向、近零现金成本**的入口——但不可规模化，定位是"打磨 + 信任 + 早期案例"，
     不是放量渠道。
   - **② 港 / 亚洲跨境理财社区。** ICP 高度聚集、口碑密度高（跨境记账、外派理财、多币种等社区）。高意向、
     低成本，靠真实价值口口相传。
   - **③ 内容 / 思想领导力（research blog）。** **唯一可规模化的低成本、高信任入口**：把 M8 的学术研究
     底座脱敏后公开成获客资产（方法论文章、研究博客）。这正契合 ICP 对"专业信任"的需求——用严谨内容建立
     信任，而非性能广告。

**3. CAC 哲学：先用创始人时间换信任与打磨，再把重心移到可复制的内容/口碑。** 早期获客主要是创始人投入
（现金 CAC 近零，换来深度信任与产品迭代），随后把获客重心逐步转向内容与口碑这类可复制、低边际成本的渠道。
**不靠付费广告烧钱起量**——对高客单、信任驱动的人群，性能广告效率低且不建立信任。

**4. 为什么这套适配 ICP。** 目标人群高复杂度、高客单、决策审慎、信任驱动。对这种人，"高触达 + 公开的专业
内容"建立信任的效率，远高于投流买量。渠道的设计本身就是定位的延伸：专业、可验证、不喧哗。

**5. alpha 在收集什么（未来的 traction slide）。** 以质化与关键行为信号为主：深度访谈中的真实引述、用户
"是否把 Vestry 当作财务决策入口"的行为、周活与留存、以及对价位的口头付费承诺。当前样本小但真实——
pre-traction 阶段，这些会被框定为 PoC 信号，并在 M14 做成可证伪里程碑。

**6. 诚实标注。** 以上为获客**计划 + 早期信号**，规模化获客效率（尤其渠道 ②③ 的 CAC 与转化）尚待 beta
验证；当前不宣称已验证的增长引擎。

---

# PART V — THE WHO & THE ASK

## Module 13 — Team (why we understand BOTH finance/econ AND AI/tech)

[HAVE]
- Founder: HKU Business School (Economics & Finance); works at a **top-tier Hong Kong family's
  single-family office**. First-hand view of how high-end wealth management actually runs AND why it
  can't serve more people (M2's cost mechanism is observed, not read).
- Founder-market fit: lives the cross-border / multi-account / multi-currency complexity; uses the
  product themselves.

✅ RESOLVED (founder, M13 grill):
- **构成** = Solo 全栈创始人，独立建成全栈（后端 agentic 编排 + 确定性 ledger + 前端），无联合创始人。
- **本模块重点 = "为什么我们同时懂金融/经济 与 AI/技术"**（模块标题本意）；**不写**人数/全职兼职/投入状态。
- 财务侧资历更新：**HKU 商学院（经济金融）+ 在香港头部家族的家族办公室工作**（比"一家家办"更强的锚）。

### Module 13 — 叙事骨架 (grounded; spine = 稀有的双域交点)

**1. 核心论点：做成 Vestry 需要同时深懂两个世界，而这两类人极少重叠。** 一边是专业财务与经济——家办/机构
真正在用的那套方法论、以及触碰普通人财务的监管边界；另一边是能真正建出生产级 agentic 系统的工程能力。
懂金融的人通常建不出可靠的多步 AI 系统；AI 工程师通常不懂家办级方法论与 advice/guidance 边界。Vestry 的
创始人正好站在这个交点上。

**2. 财务 / 经济这一侧：不是读来的，是亲眼所见。** 创始人毕业于 HKU 商学院（经济金融），现就职于香港
**头部家族的家族办公室**——第一手看清高端财富管理实际如何运转，以及它**为什么在结构上服务不了更多人**
（M2 的成本机制、排除阶梯，是工作现场的观察，而非二手资料）。这决定了 Vestry 把"家办四件事"对到了
真问题上，也是产品里那套专业方法论的来源。

**3. AI / 技术这一侧：一个人把全栈建了出来。** 创始人独立建成全栈系统——后端 agentic 编排、确定性复式
账本与金融工程引擎、数字核验闸门、以及面向用户的完整应用与前端。执行力可客观验证（OUTCOME 级，不展开
底牌）：200+ 测试模块、38 个数据库迁移、结构化日志与链路追踪的全栈 ledger + agent 系统——是生产级工程，
不是演示原型。

**4. 交点的意义：正因两侧都懂，才做得出这件难做的事。** 把家办级专业方法论"编译"成可信软件（M8 的核心
护城河）、把数字核验与人审闸门做成天生合规的架构（M9）、并踩准 advice/guidance 的边界——这三件都要求
同时具备金融判断与工程实现。单懂任一侧都不够。

**5. 创始人-市场契合（founder-market fit）：本人就是用户。** 创始人自身就是跨境、多账户、多币种复杂度的
当事人，自用产品、在自己的真实账本上迭代——既是建造者，也是第一个被服务的目标用户。

## Module 14 — Key assumptions & validation plan (PoC milestones & results)

[HAVE]
- Stage: technical MVP, entering market validation.
- Implemented & demonstrable: real ledger understanding, proactive questioning, quantitative
  analysis, numeric traceability, skills process, long-term personalization (memory).
- Riskiest assumptions to validate: (a) people will trust an AI for real money decisions; (b) they'll
  make Vestry the decision entry point; (c) willingness to pay; (d) retention via flywheel.

✅ RESOLVED (founder, M14 grill):
- **当前验证状态** = **仅创始人自用，尚无外部用户**（pure pre-traction）。诚实框为 PoC：**产品能力已证、
  市场需求待验**，二者分清。
- **raise 要买的 2–3 个可证伪里程碑** = ① N 名活跃 alpha（50–100）+ X% 周活留存；② Y% 把 Vestry 当决策
  入口 / 口头愿付 $Z；③ 单体经济验证（实测单用户 token 成本落入毛利目标）。下方数字为工作目标值、可调。

### Module 14 — 叙事骨架 (grounded; 诚实 PoC + 可证伪里程碑)

**1. 阶段定性：技术 MVP 完成，进入市场验证；当前仅创始人自用。** 我们不夸大——除创始人本人在自己的真实
账本上长期使用外，**尚无外部用户**。因此本模块严格区分两件事：**"产品能不能做到"已经被证明（技术 PoC）**，
而**"市场会不会买"仍待验证（市场 PoC）**。把这条线划清楚，是这份计划的诚实底色。

**2. 已验证的部分（技术 PoC，均可现场演示）。** 真实账本理解、主动澄清式提问、定量分析、每个数字可溯源、
专业方法论的调用流程、以及随使用沉淀的长期个性化（记忆）——这些都已实现且可演示。也就是说，"一个软件能
像专业财务办公室那样在真实账本上推理"这件事本身，已经不是假设。

**3. 尚待验证的最危险假设（诚实列出）。** 真正的不确定性在市场侧：(a) 人是否愿意把真金白银的决策交给 AI；
(b) 是否会把 Vestry 当作财务**决策入口**（而非偶尔一问）；(c) 付费意愿与价位；(d) 飞轮是否真能驱动留存。
这四条决定生意是否成立，而它们目前都**尚未**被外部数据验证。

**4. raise 要买的可证伪里程碑（达不到即为负信号）。**
   - **里程碑一 — 真实使用与留存（验证 a + d）：** 招募并激活 **50–100 名活跃 alpha 用户**，周活留存
     **≥ 40%**（工作目标，可调）。
   - **里程碑二 — 决策入口与付费意愿（验证 b + c）：** **≥ 50%** 的活跃用户把 Vestry 当作某个真实财务
     决策的入口，且对 **$180–300/年** 价位给出明确口头付费承诺（或试用转付费）。
   - **里程碑三 — 单体经济验证（验证 M11 假设）：** 实测单活跃用户月推理成本落入毛利目标区间
     （工作目标 ≤ $3–4/月，对应早期 ≥ 70% 毛利路径）。

**5. 诚实标注。** 上述均为**计划中的验证里程碑**，不是已达成结果；具体数字为工作目标、将随 alpha 数据
校准，并据此回填 M15 的财务预测。我们把"被证伪"当作有价值的信号，而非要规避的风险。

## Module 15 — Financial projections (3–5yr P&L)

[HAVE]
- Inputs needed: pricing, conversion, CAC, token COGS, infra, headcount plan, churn.

✅ RESOLVED (founder, M15 grill): 按**标注假设建自下而上 3–5 年模型**（用户/价/转化/COGS/burn + 区间 +
三情景），全部假设明标。下方为中性情景；悲观/乐观见敏感性。**这是假设模型，不是预测承诺**，alpha 数据
（M14）落地后回填重算。

### Module 15 — 模型假设（全部为假设，labeled）
- **ARPU** = **$200/年**（M11 区间 $180–300 取中；Pro 订阅，试用转付费，无永久免费层）。
- **付费用户爬坡（期末，中性）**：Y1 500 → Y2 2,500 → Y3 10,000 → Y4 25,000 → Y5 50,000。
  锚定校验：Y5 的 50k ≈ 港新滩头可触达约 100 万人的 **~5%**，仍 ≪ SAM（~2,000 万）→ 不依赖乐观渗透。
- **毛利率**（agentic token + 基础设施，随规模与 LLMflation 改善）：Y1 60% → Y2 68% → Y3 75% →
  Y4 80% → Y5 83%。
- **人数（中性）**：Y1 ~3（创始人 + 1–2 工程师）→ Y2 ~6 → Y3 ~12 → Y4 ~20 → Y5 ~30。
- **OpEx**（人力为主 + GTM + 合规法律 + G&A）：Y1 $0.5M → Y2 $1.2M → Y3 $2.8M → Y4 $5.0M → Y5 $7.5M。
- **流失/留存、转化、CAC**：以 M14 里程碑（周活留存 ≥40%、试用转付费、内容/口碑低 CAC）为隐含驱动，
  数值待 alpha 校准。

### Module 15 — 中性情景 P&L（USD，假设）

| 年 | 付费用户(期末) | 营收 | 毛利率 | 毛利 | OpEx | EBIT |
|---|---|---|---|---|---|---|
| Y1 | 500 | $0.10M | 60% | $0.06M | $0.5M | −$0.44M |
| Y2 | 2,500 | $0.50M | 68% | $0.34M | $1.2M | −$0.86M |
| Y3 | 10,000 | $2.0M | 75% | $1.5M | $2.8M | −$1.3M |
| Y4 | 25,000 | $5.0M | 80% | $4.0M | $5.0M | −$1.0M |
| Y5 | 50,000 | $10.0M | 83% | $8.3M | $7.5M | **+$0.8M** |

- **盈亏平衡**：中性情景约在 **Y5** 接近/转正。累计经营性消耗（Y1–Y4）约 **−$3.6M** → pre-seed 仅覆盖
  Y1 的验证阶段，增长阶段需后续 seed / A 轮（接 M16）。

### Module 15 — 敏感性（两个旋钮：用户爬坡 × ARPU）
- **悲观**：爬坡减半（Y5 ~25k）、ARPU $150 → Y5 ARR ~**$3.75M**，Y5 仍未平衡，需更长 runway / 追加融资。
- **中性**（上表）：Y5 ARR **$10M**，约 Y5 平衡。
- **乐观**：爬坡更快（Y5 ~90k）、ARPU $240 → Y5 ARR ~**$21.6M**，约 **Y4** 平衡。

### Module 15 — 叙事骨架 (grounded)
**1.** 这是一个**自下而上、假设明标**的模型，不是预测承诺：先有可触达人群与单客价，再叠加毛利与人力
节奏，而非自上而下套一个市场份额。**2.** 中性情景下，5 年营收约 $10M ARR、约 Y5 接近盈亏平衡；驱动力是
订阅营收随付费用户爬坡，毛利随规模与推理降价（LLMflation）从早期 ~60% 收敛到 80%+。**3.** 最敏感的两个
变量是付费用户爬坡与 ARPU——二者正是 M14 要用 alpha 验证的；数据落地后本表回填重算。**4.** pre-seed 只
负责买到验证里程碑（M16），不假设它支撑到盈利；增长阶段的消耗由后续融资覆盖。

## Module 16 — Funding plan, milestones & exit strategy

[HAVE]
- Footer signals investor outreach already; quick BP describes short-term C-side, long-term B-side
  (tax planning, cross-border, family-office, enterprise financial analysis).

✅ RESOLVED (founder, M16 grill):
- **融资** = **Pre-seed，~$500k–$1M**，买 **12–18 个月 runway**，达成 M14 的三个里程碑（首批付费验证）。
- **资金用途** = **工程为主（招 1–2 名工程师减 solo 瓶颈）+ GTM（内容 / concierge）+ 少量合规法律意见。**
- ⚠️ **退出论 = 方向性默认（待创始人确认）**：战略收购方（财富平台 / 新银行 / 家办软件如 Turoid /
  跨境 fintech）或长期独立订阅生意。

### Module 16 — 叙事骨架 (grounded)

**1. 融资本轮：pre-seed，$500k–$1M，买验证而非增长。** 本轮目标明确——用 12–18 个月跑出 M14 的三个
可证伪里程碑（真实活跃与留存、决策入口与付费意愿、单体经济验证），把"市场会不会买"这条最大不确定性
降下来，从而把下一轮 seed 的风险敞口收窄。pre-seed 不假设支撑到盈利（接 M15：它只覆盖 Y1 验证阶段）。

**2. 资金用途（建议拆分，可调）。**
   - **工程 / 产品 ~55%**：招 1–2 名工程师，减轻 solo 瓶颈，把已建成的全栈系统从技术 MVP 推向可规模化
     服务首批付费用户。
   - **GTM ~25%**：低成本、高信任渠道为主——research blog（复用 M8 学术底座）、跨境社区、创始人 concierge
     （接 M12），不投流烧钱。
   - **合规 / 法律意见 ~8%**：advice/guidance 边界的法律意见与分市场合规姿态（接 M9），把红线划清楚。
   - **G&A / 储备 ~12%**：基础设施、运营与缓冲。

**3. 里程碑—融资节奏对齐。** 本轮 pre-seed → 达成 M14 三里程碑 → 以"首批付费 + 单体经济验证"的证据去
募 seed（增长阶段消耗，对应 M15 的 Y2–Y4）。每一轮买的都是下一组被证伪/被验证的事实，而非空泛增长。

**4. 退出（方向性，投资人必问）。** Vestry 既可作为长期独立的订阅制生意持续经营，也具备清晰的战略退出
路径：对**财富管理平台、新银行、家办 / 财富软件（如 Turoid）、跨境 fintech** 而言，一套"自有真账本 +
专业方法论 + 合规可审计架构 + 跨境定位"的资产具有并购价值（补其所缺的用户侧智能与跨境能力）。此处为
方向性陈述，具体退出策略待创始人确认后定稿。

---

## Cross-cutting open questions
- Brand/name: "Vestry" — keep? (origin/meaning worth a line in the deck?)
- Geography in the deck: lead with HK/Asia, or global with HK as founder-market fit?
- How much to reveal of the architecture publicly vs keep as trade secret?
