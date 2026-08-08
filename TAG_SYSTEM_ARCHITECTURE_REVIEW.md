# Vestry Tag 系统架构审视

- 文档类型：架构审视与重构决策输入
- 日期：2026-08-06
- 状态：三轮审视完成；第三轮已复核公开契约、真实存量、迁移闭环与 tag-scoped goal
- 范围：Ledger transaction、subscription、installment、tag-scoped budget/goal，以及 HTTP、CLI、Agent、generated frontend Adapter
- 不在范围：Git/release tags、Quant diagnosis tags、evaluation labels、RAG metadata tags、runtime skill metadata

## 1. 结论摘要

当前问题不是 `Fixed Expenses`、`Daily Expenses`、`Unexpected Expenses` 三个值本身被硬编码。
它们具有明确且封闭的金融计算语义，由产品拥有并集中定义一次是合理的。

真正的问题是：一个 `tags: string[]` 同时承载了至少三种不同领域概念，而三个英文展示字符串又被用作持久化 identity、预算规则 key、排序依据、Agent contract 和 UI 文案。调用方因此必须理解 alias、展示名、业务角色、排序、写入限制和 legacy 恢复规则，导致 Interface 泄漏、Module 缺少 Depth、变更缺少 Locality。

```mermaid
flowchart LR
    T["tags: string[]"] --> B["Business classification<br/>Fixed / Daily / Unexpected"]
    T --> U["User labels<br/>travel / work / arbitrary ledger name"]
    T --> P["Legacy provenance<br/>subscription / installment / import markers"]
    T --> Q["List / Summary / Breakdown"]
    T --> G["Budget / Quant / Onboarding"]
    T --> A["Agent / Automation / UI"]
```

第一轮已经确认若干不只是维护性问题、而是会改变结果的行为分叉：

1. `__untagged__` 的 SQL 与 Python 定义不同，历史 alias 可能让 summary 金额和 entries 不一致。
2. 自由标签在 transaction list SQL 与 analytics Python 路径中的匹配语义不同。
3. HTTP、Agent、UI 对“expense/income 是否必须有业务标签、transfer 是否允许业务标签”的规则不同。
4. alias normalization 只做 exact lookup；大小写和前后空白会悄悄变成自由标签并绕过单分类 invariant。
5. `/transactions/business-tags` 是 observed usage count，不是真正的 catalog；空账本仍依赖前端 fallback。

第二轮从全部 persistence writers 反向追踪 consumers，又确认：

6. Budget API 接受任意 tag scope，但花费归集只识别三类 Business classification；可以保存一个永远无法正确归集的预算。
7. Automation editor 把 `tags` 当字符串字段，runtime 实际收到数组；`eq`/`ne` 和 `contains` 的行为与 UI 文案不符。
8. Transaction partial update 会继承原 tags；只修改 transaction type 时可把旧分类带入 transfer，或把未分类状态带入 expense。
9. Migration、admin reset、demo seed 存在绕过统一 write service 的 writer；当前 audit 又只检查多分类，不能证明这些旁路满足契约。
10. Installment finance fee 被计入 Budget/EI，却固定写成无分类 expense；这是尚未被产品 policy 明确的归集缺口。
11. `subscription`、`installment`、`auto_post` 与 `demo-daily` 暴露出两条并存的 provenance 通道：typed source fields 与 string tags；其中 `demo-daily` 仍是 active user-visible tag。
12. Agent 批量 transaction proposal 的 Interface 声称原子提交，tags 却延迟到逐项执行时才校验；后项失败可能留下前项已落账。
13. CSV mapping 能识别 tags 列，但 normalization 与 commit payload 都不消费它，导入标签会静默丢失。

第三轮从公开 Interface 与最新本地数据库反向验证，又确认：

14. Goal 公开支持 `scope_type="tag"`，但 evaluator 完全不读取 scope；它目前只是 prompt metadata，不会改变计算范围。
15. normalization 只保护新写入，没有版本化 backfill；最新 schema 下的存量仍大量使用 legacy aliases，并保留 system markers。
16. 严格 tag audit 会把这批混合存量判为 100% 合规，说明它审计的是一个远窄于真实领域 contract 的子集。
17. HTTP 对 malformed `tags` 不是返回 422，而是静默转成空数组；update 因此可意外清空标签。
18. `/transactions/business-tags` 的 usage count 混合 expense、income 与 transfer，与 Budget 的 expense-only 消费 cohort 不同。
19. CLI transaction Adapter 已与 repository 参数脱节，create/update 会在 tag persistence 之前失败；`--tag` contract 实际不可达。
20. `entry_kind` 虽替代了部分 system tags，却仍是 caller 可任意写的字符串，且没有与 `source_type/source_id` 形成不可拆分的 typed provenance Interface。

建议优先顺序：

1. 先锁死写入、审计与查询的 characterization tests，阻止继续产生不可解释数据。
2. 稳定 Business tag taxonomy 的领域 identity 与语义。
3. 统一 tag selection/aggregation 的全部查询行为。
4. 再拆分 typed classification、user labels 与 provenance 的 persistence。
5. 最后收拢 Budget、Quant、Onboarding 的 expense-behavior policy。

## 2. 已阅读的领域决策

### 2.1 Transaction tag view

`docs/plans/2026-03-16-transaction-tag-view.md` 的目标是：单一 canonical ledger 下，用 transaction tags 恢复旧 ledger view；不要重新把 `ledger_id` 带回普通交易 UI。

这意味着历史 ledger name 可能作为 tag 保留下来，但并不意味着所有历史 ledger name 都是 Business classification。

### 2.2 Dual-layer budgeting

`docs/superpowers/specs/2026-04-06-budgeting-design.md` 明确规定：

- root categories 是结构层；
- Business tags 是第二层预算分类；
- 每笔交易最多一个 Business tag；
- 第一版分类为 Fixed、Daily、Unexpected；
- system/import semantics 应由 `entry_kind`、`source_type`、`source_id` 等字段承载，而不是 tags。

因此，当前代码中的 “database-driven budgetable tags” TODO 不能被简单理解为“把三类变成任意用户配置”。如果要允许用户自定义预算分类，需要重新打开产品决策；这不是纯重构。

### 2.3 Domain glossary 缺口

`CONTEXT.md` 尚未定义以下概念：

- Business classification；
- User label；
- Historical ledger view tag；
- Legacy provenance marker。

代码中因此交替出现 business tag、budget tag、ledger tag、historical ledger tag 等名称。后续进入具体设计前，应先在 `CONTEXT.md` 中固定领域词汇。

## 3. 当前实现地图

### 3.1 Persistence

- `vestry/ledger/models.py`
  - `TransactionModel.tags`: JSONB string array；
  - `SubscriptionModel.tags`: JSONB string array；
  - `InstallmentModel.tags`: JSONB string array；
  - `BudgetModel.scope_type = "tag"` 时，`scope_value` 保存可变字符串。
- `alembic/versions/20260316_0003_consolidate_single_ledger.py`
  - 将旧 ledger name 追加到 transaction tags；任意 ledger name 都可能进入数组。
- 当前没有数据库约束保证“一笔交易最多一个 Business classification”，也没有 tags 的专用 GIN/typed classification index。

### 3.2 Canonicalization

`vestry/ledger/tag_query.py` 同时拥有：

- canonical/legacy/short alias tuples；
- alias → 英文展示字符串映射；
- system/import blacklist 和 prefix rule；
- write normalization；
- read normalization；
- business tag extraction；
- filter equivalence；
- Agent prompt 文案片段。

该 Module 已经承担很多职责，但它的 Interface 仍向 caller 暴露 representation。Budget、Onboarding、Quant、Agent 和前端继续复制标签值与规则。

### 3.3 主要消费者

- Transaction list、summary、category breakdown；
- Budget allocation、comparison、pace history；
- Quant cash-flow resilience；
- Onboarding baseline、draft、progress、health snapshot；
- Bookkeeping defaults、habit suggestions；
- Subscription/installment defaults 与 posting；
- Agent tool declarations、prompt 和 proposal UI；
- Transaction editor、filter、automation editor；
- CLI 与 admin import/migration adapters。

## 4. 第一轮确认的正确性风险

### F-01：`__untagged__` 在 SQL 与 Python 中含义不同

严重度：高

证据：

- `vestry/ledger/repositories/transaction.py:124-145`
  - SQL 仅检查 `CANONICAL_LEDGER_TAGS` 三个英文 long labels。
- `vestry/ledger/repositories/analytics.py:59-85`
  - Python 通过 `extract_business_tag_from_stored` 识别 short、英文和中文 legacy aliases。
- `vestry/ledger/repositories/analytics.py:2400-2422`
  - summary entries 又复制了只检查三个英文 labels 的 SQL。

影响：

- 保存为 `日常`、`日常开支`、`daily` 的历史行，在 flow totals 中是已分类；
- 同一行在 list/summary entries 的 `__untagged__` SQL 中可能被视为未分类；
- summary 的金额、entries 与 transaction list 可能无法互相解释。

现有测试为什么未发现：

- `tests/test_transaction_tag_view_api.py` 主要 monkeypatch repository，只验证参数透传；
- `tests/test_ledger_transactions_query.py` 的 alias 测试使用 in-memory fake，未执行真实 JSONB predicate。

### F-02：自由标签的查询语义分叉

严重度：高

证据：

- `business_tag_literals_for_filter("travel")` 会返回 `{"travel"}`，transaction repository SQL 可以执行 JSONB contains；
- `row_matches_business_tag_filter(["travel"], "travel")` 会先调用 `extract_business_tag_from_stored`，后者只提取三类 Business classification，因此返回 false。

影响：

- list 可能能筛选自由标签；
- summary/category breakdown/其他 analytics 路径可能匹配不到同一标签；
- `tag` 参数到底表示 Business classification 还是任意 user label，没有稳定 Interface。

### F-03：写入 invariant 跨 Adapter 不一致

严重度：高

证据：

- `vestry/presentation/schemas/transactions.py`
  - HTTP create/update 允许 tags 为空；normalization 不根据 transaction type 校验。
- `vestry/agents/ledger/tools.py:2703-2711,2786-2794`
  - Agent contract 声称 expense/income 必须恰好一个 budget tag。
- `vestry/prompts/agents/strategist/unified-system-v1.md:31`
  - prompt 进一步规定 transfer 不应获得 budget tag。
- transaction write path 没有统一执行上述 transaction-type policy。

影响：

- 直接 HTTP 可以创建 tagless expense/income；
- 直接 HTTP 可以为 transfer 保存 Business classification；
- 同一业务动作通过不同 Adapter 得到不同 invariant。

### F-04：exact alias lookup 允许静默漂移

严重度：中高

证据：

- `vestry/ledger/tag_query.py:59-105` 使用直接 dict lookup；
- `frontend/src/shared/businessTags.ts:23-45` 复制同样策略。

已验证示例：

- `"DAILY"` 被保留为自由标签；
- `" Daily Expenses "` 被保留为自由标签；
- `["daily", " Daily Expenses "]` 会写成 `["Daily Expenses", " Daily Expenses "]`，绕过“同一分类只能有一个”的意图。

### F-05：非法历史多分类行没有统一恢复策略

严重度：中高

证据：

- `extract_business_tag_from_stored` 返回数组中第一个识别出的 Business tag；
- Budget 另有 fixed → daily → unexpected priority；
- tests 固化了各自实现，却没有跨路径一致性测试。

影响：同一条 legacy row 在 transaction view、Budget attribution 和 suggestion 中可能被归到不同分类。

### F-06：Business tags endpoint 不是定义 catalog

严重度：中

证据：

- `vestry/ledger/repositories/transaction.py:60-86` 读取 ledger 全部 tag arrays 后在 Python 中计数；
- endpoint 只返回 observed strings/counts，不返回稳定 identity、role、eligibility、alias 或 display metadata；
- `frontend/src/shared/businessTags.ts:16-110` 因此再次定义 fallback、alias 和 compact label。

影响：

- 空账本无法从后端发现产品定义；
- 新 definition 在第一笔交易出现前不可选；
- frontend/generated contract 没有消除 taxonomy drift；
- 数据增长后存在全表搬运和 Python aggregation 风险。

## 5. 硬编码分类

### 5.1 合理的领域常量

以下内容可以由产品代码拥有，但必须只定义一次：

- Built-in Business classifications 的稳定 machine identities；
- semantic roles；
- deterministic ordering；
- 哪些 role 参与 fixed pace、necessary expense 和 baseline closure；
- classification cardinality。

### 5.2 应删除的 representation duplication

- Backend 与 frontend 各自的 alias maps；
- Budget repository 再次维护的 priority、long labels、default tags、aliases；
- Onboarding schemas/defaults/progress 中以英文展示字符串作为 key；
- Quant 中以英文展示字符串选择和组合 cash flow；
- Agent tool declarations 与 prompt 中手写同一 literal list；
- UI 中复制 `__untagged__` magic string；
- 两个几乎相同的 business-tags query hooks。

### 5.3 不应继续存在于 tags 的数据

- subscription、installment、auto_post、settle 等 operational markers；
- `cookie_refund_of:*` 等 provenance；
- 能由 `source_type`、`source_id`、`entry_kind` 或 import metadata 表达的信息。

### 5.4 当前的“双轨”不是一种状态，而是三种

| 语义 | Typed / authoritative path | String-tag path | 当前判断 |
|---|---|---|---|
| Subscription occurrence | `source_type="subscription"`、`source_id`、`entry_kind="subscription_charge"` | legacy `subscription`、`auto_post` tags | typed path 已完整；tag path 应仅保留迁移期 read compatibility |
| Installment occurrence | `source_type="installment"`、`source_id`、`entry_kind="installment_charge"` | legacy `installment` tag | typed path 已完整；tag path 应仅保留迁移期 read compatibility |
| Auto-post policy | subscription/installment 的 `auto_post: bool` | legacy `auto_post` tag | bool 是唯一应写 contract |
| Demo provenance | `external_ref` 以 `demo-daily:` 开头 | `demo-daily` free-form tag | 两条都是 active；tag 没被 blacklist，会进入 UI/catalog/search |
| Expense behavior | 输入 alias `fixed/daily/exceptional`，normal writer 存 long label | frontend、Budget、seed 再维护 alias/label/role | 不是 provenance，但 identity、input alias、storage/display 被混成多层字符串实现 |

因此不能笼统地“统一 Business tag 与 System tag”。正确边界是：

- Business classification 保留为 typed domain identity；
- free-form user labels 保留独立能力；
- subscription/installment/demo/import 等 provenance 只走 typed source/metadata；
- `SYSTEM_AND_IMPORT_TAGS` 在迁移期是 Legacy Adapter 的 blacklist，不应再被描述成新的 system-tag taxonomy。

## 6. Deepening opportunities

### Candidate 1：深化 Business tag taxonomy Module

**Files**

- `vestry/ledger/tag_query.py`
- `vestry/ledger/repositories/budget.py`
- `vestry/agents/quant/agent.py`
- `vestry/onboarding/*`
- `vestry/orchestrator/onboarding_runtime.py`
- `vestry/agents/ledger/tools.py`
- `frontend/src/shared/businessTags.ts`

**Problem**

当前 caller 必须知道 canonical label、alias、display label、priority、eligible transaction types 和金融 role。Module 的 Interface 接近 Implementation 的复杂度，Depth 不足。

**Solution**

建立一个集中拥有稳定 identity、semantic role、展示 metadata、alias、排序和 eligibility 的 deep Module。Built-in roles 仍可由领域定义；展示与输入兼容知识不再散落到 caller。

**Benefits**

- Locality：改名、本地化、弃用 alias、调整 eligibility 集中发生；
- Leverage：write、Budget、Quant、Onboarding、Agent 和 frontend 共用同一 taxonomy；
- 测试以 taxonomy Interface 为 test surface，使用表驱动 conformance cases。

### Candidate 2：深化 tag selection/aggregation Module

**Files**

- `vestry/ledger/repositories/transaction.py`
- `vestry/ledger/repositories/analytics.py`
- `vestry/ledger/repositories/budget.py`
- `vestry/ledger/transaction_query.py`
- `vestry/application/services/habit.py`

**Problem**

alias、untagged、any/not、usage count、Budget attribution 与 invalid legacy arbitration 分别实现，SQL 和 Python Adapter 已经产生不同语义。

**Solution**

让一个 deep Module 唯一拥有 selection/aggregation 规则以及数据库 predicate compilation。Legacy JSONB 与未来 canonical persistence 分别作为 Adapter，通过同一 Interface 接受 conformance tests。

**Benefits**

- Locality：修复 alias 或 untagged 一次即可覆盖所有 caller；
- Leverage：数据库侧过滤/聚合与索引可以复用；
- tests 可断言 list rows、summary totals/entries、breakdown 与 Budget attribution 对同一数据一致。

### Candidate 3：拆分 typed classification、user labels 与 provenance

**Files**

- `vestry/ledger/models.py`
- `alembic/versions/20260212_0001_create_ledger_schema.py`
- `alembic/versions/20260316_0003_consolidate_single_ledger.py`
- `vestry/application/admin/import_cookie.py`
- `vestry/application/admin/reset_ledger.py`
- transaction/subscription/installment repositories

**Problem**

同一 JSONB array 混合三种概念，数据库无法 enforce classification cardinality、Budget identity 或 referential integrity。system blacklist 是负向知识，新增 provenance 类型必须继续修改 scrubber。

**Solution**

让 Business classification 成为稳定 typed assignment，user labels 成为独立 assignment，operational/import provenance 进入既有来源字段。迁移期保留 legacy JSONB reader 与 canonical persistence 两个 Adapter；完成 backfill/audit 后收缩 legacy Adapter。

**Benefits**

- Locality：约束由 persistence Module 保证；
- Leverage：查询、Budget join、usage count 可使用稳定 identity 和索引；
- rename/localize 不再修改历史 transaction 或 Budget identity；
- migration tests 可验证幂等、未知旧值隔离和 recurring propagation。

### Candidate 4：深化 expense-behavior policy Module

**Files**

- `vestry/ledger/repositories/budget.py`
- `vestry/agents/quant/agent.py`
- `vestry/onboarding/baseline_resolver.py`
- `vestry/onboarding/drafts.py`
- `vestry/onboarding/budgeting.py`
- `vestry/onboarding/health.py`

**Problem**

这些 caller 重复的不只是标签文案，还包括 fixed allowance、necessary expense composition、required role set、percentage closure、baseline blending 和 recurring defaults。金融公式缺少 Locality。

**Solution**

将上述规则集中到一个 deep policy Module；caller 消费 role-keyed observations 和计算结果，不再自行索引英文 label dict。

**Benefits**

- UI 文案和 alias 变化不能影响金融数值；
- Budget、Quant 和 Onboarding 复用同一 policy，产生 Leverage；
- tests 转为 role-level examples，显式覆盖缺类、未知类、百分比闭包与 legacy aliases。

### Candidate 5：让各 Adapter 投影自同一 catalog

**Files**

- transaction presentation schemas/router
- generated frontend models
- `frontend/src/shared/businessTags.ts`
- transaction editor/filter
- ToolPermissionCard
- automation editor
- Agent tool declarations 与 prompt context

**Problem**

HTTP contract 只有 observed strings/counts，无法表达 taxonomy。Generated types 因此没有消除 drift，frontend、Agent 和 automation 仍手写规则。

**Solution**

让 HTTP/generated/frontend/Agent adapter 从 Candidate 1 的 Module 投影定义与使用信息；filter mode 不再伪装成 tag literal。

**Benefits**

- 删除 fallback maps、magic sentinel、重复 hooks 和 prompt literal；
- catalog definition 在零使用量时仍然存在；
- contract tests 可覆盖 domain catalog 到各 Adapter 的投影一致性。

## 7. 测试缺口

后续至少需要覆盖：

1. 同一真实数据库 fixture 下，legacy alias 的 list、summary totals、summary entries、breakdown 与 Budget attribution 一致。
2. `__untagged__` 对 canonical、short、Chinese legacy、free-form-only、system-only rows 的统一定义。
3. trim/casefold/Unicode normalization 与 alias collision。
4. 非法历史多分类 row 的确定性恢复或显式 unavailable/invalid 状态。
5. HTTP、Agent proposal、approval edit、automation、CLI/import 的 write policy parity。
6. transfer、income、expense、subscription、installment 的 classification eligibility。
7. legacy JSONB 与 canonical persistence Adapter 的 conformance suite。
8. migration/backfill 幂等、未知旧 ledger name 隔离、Budget identity 保持。
9. tag filtering/aggregation 的 query plan 与索引验证。
10. 空账本仍可获取完整 taxonomy definition。
11. Budget API 拒绝未知 classification identity；保存后的每个 tag scope 必须能归集同 identity 的 spend。
12. Automation `tags` 的 contains/eq/ne 对数组执行元素级语义，并覆盖 alias、substring 与多标签输入。
13. 只改变 transaction type 的 partial update 必须重新执行 classification eligibility policy。
14. migration/admin reset/demo seed 等所有旁路 writer 必须通过与正常 write service 相同的 conformance suite。
15. audit 必须发现 non-canonical、case/whitespace drift、tagless required type、forbidden type、system marker 与 multi-classification。
16. installment principal/fee 的 Budget、EI、category 与 classification 继承规则需要显式测试。
17. Agent batch approval 必须证明 transaction rows 在同一 transaction boundary 内通过预校验并原子提交。
18. CSV tags column 必须明确选择 preserve/normalize/reject，禁止识别后静默丢弃。
19. system provenance 不得进入 global search、API response、automation event 或 observed tag catalog。
20. demo seed 必须验证最终持久化值，而不只验证送入 writer 前的 fixture literals。

## 8. 推荐实施顺序

### Phase 0：锁定行为

- 数据审计：统计 canonical、alias、unknown、system marker、multi-classification、whitespace/case variants；
- 增加跨 Adapter characterization tests；
- 明确 unknown/multi-classification legacy policy。
- 在修复 audit 前，不把 `scripts/audit_transaction_tags.py --strict` 的 PASS 当作契约成立证据；
- 在明确归类策略前，不批量运行带 `--apply` 的 default-tag backfill。

### Phase 1：建立 Locality

- Candidate 1：稳定 taxonomy identity 与 role；
- Candidate 2：统一 selection/aggregation；
- 先修复现有结果分叉，不迁移 persistence。

### Phase 2：迁移 persistence

- Candidate 3：增加 canonical typed assignment；
- backfill + dual-read verification；
- Budget scope 迁移到稳定 identity；
- 收缩 legacy Adapter。

### Phase 3：收拢消费者

- Candidate 4：集中金融 policy；
- Candidate 5：统一 HTTP/generated/frontend/Agent projections；
- 删除 representation duplication。

## 9. 尚未决策的问题

进入 Interface 设计前需要回答：

1. 三类是否永远是产品内建、不可由用户新增？
2. 历史 ledger name 应作为 user label、legacy view metadata，还是需要独立维度？
3. 普通 expense/income 是否必须分类，还是允许明确的 unclassified 状态？
4. Subscription/Installment 的分类修改影响未来 posting，还是也重写历史 projection？
5. 多分类 legacy row 是按 priority 恢复、按 first-write 恢复，还是标记 invalid 等待人工处理？
6. 自由标签是否应参与 transaction analytics filters，还是只用于搜索/组织？
7. Business classification 是否只适用于 expense？当前 Agent 也要求 income 分类，但 Budget/Quant 只消费 expense。
8. Installment fee 应继承 principal classification/category/exclusion，还是作为独立的 unbudgeted expense？
9. 对未知 tag scope 的 Budget 请求应拒绝、保存为 user-label budget，还是引入独立维度？

## 10. 第二轮审视

状态：完成。

方法：不再以标签常量为入口，而枚举 `TransactionModel`、`SubscriptionModel`、`InstallmentModel` 的构造与 `.tags =` 写入点，再逐一反查 Budget、Analytics、Automation、Agent、UI 与修复脚本。第二轮没有推翻 F-01 至 F-06；它确认这些分叉来自缺少统一领域 Interface，而不只是遗漏几个常量。

### F-07：Budget 接受无法归集的任意 tag scope

类型：新增发现

严重度：高

证据：

- `vestry/presentation/schemas/budgets.py:88-93` 对 tag scope 只要求 `scope_value` 非空；
- `vestry/presentation/schemas/budgets.py:249-255` 的 plan tag allocation 也接受任意字符串；
- `vestry/ledger/repositories/budget.py:2557-2605` repository 仍只 trim，不验证 taxonomy membership；
- `vestry/ledger/repositories/budget.py:1572-1624,2020-2062` 花费端却通过 `extract_business_tag_from_stored` 归集，只能提取三类 Business classification。
- `vestry/ledger/models.py:930-963` 的 DB constraint/unique identity 也只验证 scope shape，仍以大小写敏感的原始 `scope_value` 为 identity；
- `vestry/ledger/repositories/budget.py:417-432` 的 plan save 会先把 aliases 规范到 dict key，同桶重复输入可能被后项静默覆盖。

可复现语义：API 可以保存 `scope_type="tag", scope_value="travel"`，transaction list 也可能保存/筛选 `tags=["travel"]`；但 Budget spending 不会把这笔交易归给 `travel`，而会显示为零使用或 unbudgeted。近似值如 `fixed expenses` 也会被接受，但 transaction writer 持久化的是 `Fixed Expenses`，两者不会稳定归集。

影响：Budget definition Interface 比 Budget execution Interface 更宽。Candidate 1 与 2 必须先于任何 UI catalog 改造；服务端保存时需要引用稳定 identity，而不是相信任意 display string。

### F-08：Automation 对 tag 数组执行字符串比较

类型：新增发现

严重度：高

证据：

- `frontend/src/features/automations/AutomationForm.tsx:1083-1088` 为 `tags` 提供 `contains`、`eq`、`ne`；
- `vestry/automation/events.py:49-57` 的 `eq`/`ne` 直接比较对象，`contains` 则把实际值与期望值都 `str()` 后做 substring；
- `vestry/automation/events.py:82-86` 将 event payload field 原样交给该 comparator；transaction event 的 `tags` 是数组。

影响：

- `eq` 的 list-vs-string 通常恒 false，`ne` 通常恒 true；
- `contains` 不是元素 membership，例如 `Daily` 会命中 `Daily Expenses`，其他自由标签也可能因 substring 意外命中；
- alias、系统标签 scrub 与 Business classification equivalence 均未进入 automation semantics。

这是 Candidate 5 之前必须单独修复的 correctness bug；automation 应消费 typed classification/user-label predicate，而不是通用字符串 comparator。

### F-09：partial update 会跨 transaction type 继承旧 tags

类型：新增发现，并加强 F-03

严重度：高

证据：

- `vestry/application/services/transaction_write.py:1160-1179` 从旧 projection 复制完整 tags；
- `vestry/application/services/transaction_write.py:275-280` partial payload 覆盖旧 payload 后统一 normalize；
- `vestry/application/services/transaction_write.py:632-643` normalization 只执行通用 tag normalization，不根据 transaction type 执行 eligibility policy。

影响：只把 expense 改成 transfer、但不提交 tags，会保留旧 Business classification；反向修改也可以把 tagless 状态带入要求分类的类型。修复不能只放在 create schema 或 Agent tool；policy 必须位于 command/write Module，并同时覆盖 create、update、recurring 与 import Adapter。

### F-10：旁路 writers 与 audit 的契约不同

类型：新增发现，并加强 F-03/F-04

严重度：高

已枚举的 writer：

- canonical production path：`vestry/application/services/transaction_write.py`；
- subscription/installment repositories：创建或更新时调用 `normalize_transaction_tags_for_write`，posting 再把当前 tags 投影到未来 transaction；
- legacy migration：`alembic/versions/20260316_0003_consolidate_single_ledger.py:160-193` 直接把任意旧 ledger name 写入 tags；
- admin/CLI reset：`vestry/application/admin/reset_ledger.py:83-93,445-485` 与 `vestry/cli/reset_ledger.py` 直接构造 transaction，并把任意来源 ledger tag 写入，transfer 也不例外；
- demo subscription seed：`scripts/seed_demo_daily_life.py:132-235,707-745` 直接构造/修改 subscription，绕过 repository normalization，且示例 subscription 没有 Business classification；
- repair script：`scripts/backfill_unbudgeted_expense_tags.py` 直接更新 row。

当前安全网不足：

- `scripts/audit_transaction_tags.py:56-79` 只在识别出的 Business aliases 超过一个时报告 violation；
- 它不会报告 non-canonical case/whitespace variants、tagless expense、带分类 transfer、残留 system markers，也不会验证 subscription/installment；
- 它还会把 `daily`、`日常开支`、`Daily Expenses` 这类同一 classification 的多个 aliases 误报为多分类，而正常 writer 会将它们合法折叠为一个 long label；
- `scripts/backfill_unbudgeted_expense_tags.py:129-160` 会把每个未识别分类的 expense 追加同一个 default tag，默认是 Daily，未依据交易/category/recurring 语义推断。

结论：这些 writer 不必全部被删除，但必须被命名为 Legacy/Admin Adapter，并通过统一 contract checker；audit 与 backfill 应共同消费 taxonomy/policy Module，不能再维护一个更窄的“契约”。

### F-11：recurring expense 的分类规则不完整

类型：新增 policy gap，并加强 F-03

严重度：中高

证据：

- subscription/installment schema 均允许 tags 为空；future posting 只继承当前 template/contract tags；
- `vestry/ledger/repositories/installment.py:725-735` principal portion 继承 installment tags 与 exclusion flags；
- `vestry/application/services/recurring_journal.py:100-139` finance fee 是独立 expense，固定 `tags=[]`、`category_id=None`，同时固定 `exclude_from_budget=False`、`exclude_from_ei=False`；
- `tests/test_recurring_journal_payloads.py:119-138` 只锁定 fee 是计入 Budget/EI 的独立 expense，没有锁定它的 classification/category attribution。

影响：同一次 installment payment 的 principal 可以归入 Fixed/Daily/Unexpected，fee 却稳定进入 unbudgeted。这里不能直接猜测产品意图；需要先回答第 9 节问题 8，再把决定放入 Candidate 4 的 expense-behavior policy。

### F-12：income 的 Business classification 没有消费者语义

类型：新增领域矛盾

严重度：中

Agent contract 要求 expense 与 income 恰好一个 budget tag，UI 也对所有 non-transfer transaction 暴露 TagPicker；但 Budget/Quant/Onboarding 的 classification 计算只读取 expense。三种标签的语义名称与 budgeting spec 都在描述 expense behavior。

影响：income 上的 Fixed/Daily/Unexpected 目前主要制造额外状态，而没有明确金融含义。应由领域决定“classification 仅适用于 expense”或定义新的 income taxonomy，不能继续让 Adapter 各自推断。

### F-13：System provenance 同时存在 typed 与 tag 两条实现

类型：用户指出、第二轮确认的核心架构问题

严重度：高

证据：

- `vestry/ledger/tag_query.py:5-10,119-141` 一方面声明 `subscription`、`installment`、`auto_post` 等是 legacy operational tags，另一方面仍保留一套独立 blacklist/scrub contract；
- `vestry/application/services/recurring_journal.py:15-95` 已用 `source_type`、`source_id`、`entry_kind` 完整表达 subscription/installment occurrence；
- `scripts/seed_demo_daily_life.py:234-270,500-518,1288-1304` 同一 subscription fixture 同时提交 `subscription`/`auto_post` tags 和 typed source fields；normal writer 会剥离前两者，所以 fixture 输入与最终 persistence 并不相同；
- `scripts/seed_demo_daily_life.py:47` 同时把 `demo-daily` 用作 `external_ref` prefix，而所有 demo rows 又保留 `demo-daily` free-form tag；该值不在 system blacklist 中；
- `frontend/src/shared/businessTags.ts:16-45`、`vestry/ledger/tag_query.py:26-81`、`vestry/ledger/repositories/budget.py:58-77` 又分别维护 Fixed/Daily/Unexpected 的 label/alias implementation。

结论：

- 正常 production posting 已经以 `entry_kind/source_type/source_id` 为 authoritative path，并不会继续把 subscription/installment/auto_post operational tags 持久化；当前不是“所有 writer 都在双写”；
- subscription/installment/auto_post tags 已不是第二套有效 domain model，而是 Legacy Adapter；应禁止新写、审计存量、设定删除窗口；
- `demo-daily` 是仍在主动制造的 provenance-as-user-label，应迁到 seed metadata 或仅使用 `external_ref/source_type`；
- demo subscription specs 本身没有 Fixed/Daily/Unexpected，payment fixture 中的 operational tags 又会被 normal writer 剥离，因此 demo subscription spend 最终稳定成为 business-untagged；
- Fixed/Daily/Unexpected 是业务分类，不应与 system provenance 合并成统一字符串 catalog，但它们需要一个稳定 identity 和由该 identity 投影出的 aliases/display metadata。

另一个维护风险是 `vestry/ledger/tag_query.py:114-117` 的注释仍称这些 system tags 会由 recurring/import services 写入；这与当前 production implementation 相反，会让后续开发者误把 legacy compatibility 当成 active contract。

这条发现加强 Candidate 1 和 3：目标不是造一个更大的 tag constants 文件，而是拆开 classification、user labels、provenance 三条 typed Interface。

### F-14：Agent batch proposal 的 tag 校验不在原子边界内

类型：独立第二轮新增发现

严重度：最高

证据：

- `vestry/agents/ledger/tools.py:2646-2650` 的 tool Interface 承诺一次批准后 atomically commit all rows；
- `vestry/agents/ledger/tools.py:3441-3503` 构建 proposal item 时不执行 tag normalization/validation；
- `vestry/application/services/proposals.py:259-301` approve-all 逐项调用 executor；
- `vestry/agents/ledger/tools.py:2231-2235` 每项 executor 都新建 `TransactionWriteService`，每个 create 使用自己的 session/transaction；
- `tests/test_ledger_proposal_tools.py:2771-2831` 只用永远成功的 fake executor 验证 group item 数量，没有覆盖真实 tag 校验失败与 rollback。

影响：batch 第一项可以成功提交，后一项再因多 Business classification 或其他 tag 错误失败；proposal group 被标记 failed，但已经落账的前项没有共同 rollback。这既违反 tool contract，也会让 retry/idempotency 与用户认知复杂化。

短期 containment：创建 proposal group 前对全部 items 调用同一 pure tag/type policy；approve-all 必须使用一个共享 Unit of Work，或把 Interface 改为明确的逐项提交并展示部分成功状态。长期应由 Candidate 1 的 typed validation 与 command batch Module 共同拥有该 invariant。

### F-15：CSV 识别 tags 列后静默丢弃

类型：独立第二轮新增发现

严重度：高

证据：

- `vestry/imports/analysis.py:247,614-629` 能把 `tags/tag/标签/標籤` 推断为 `tags_source`；
- `vestry/imports/normalization.py:471-609` 构建 `CsvTransactionDraft` 时不读取该 mapping；
- `vestry/imports/store.py:9805-9833` 的 commit payload 也不包含 tags；
- 全仓只有 `tags_source` 的定义，没有消费点。

影响：用户文件中明确提供的 Business classification 或 free-form label 会在无错误、无 warning 的情况下消失。这里需要先定义 CSV tag grammar（分隔符、alias、未知值、system marker policy），然后通过统一 normalization Module；若暂不支持，mapping 阶段必须明确拒绝/告警，不能宣称已识别。

### F-16：Legacy system tags 仍能进入 user-facing search/response

类型：独立第二轮新增发现

严重度：中高

证据：

- `vestry/ledger/tag_query.py:7-10` 声称 system/import tags 会从每个 user-facing read、suggestion 和 write path 移除；
- `vestry/ledger/repositories/global_search.py:100-139` 却把 transaction 与 installment 的原始 `tags::text` 拼入 searchable；
- `vestry/application/services/transaction_write.py:1270-1337` response/automation event payload 直接返回 raw stored tags，而不是 `normalize_tags_for_api`。

影响：历史 `subscription`、`默认`、`cookie_refund_of:*` 等实现标记可以影响搜索命中/排名，也可能通过 idempotent replay 或 automation event 再暴露。System scrub contract 必须位于统一 read projection，而不是要求每个 consumer 记得调用 helper。

### 第二轮补充观察：性能与 mutation 边界

- `TransactionModel.tags` 是无 typed constraint 的 JSONB，transaction list 使用 containment，而 business-tag counts 会把全账本 tag arrays 拉到 Python；当前没有 tags GIN/typed classification index。数据量增长后，Candidate 2/3 需要同时给出 query plan 与 index 方案。
- Installment create/response 包含 tags，但 update schema/repository 只允许 name、notes、auto_post；Subscription 则允许更新 tags。若 classification 是可纠正的元数据而非金融条款，这个 mutation policy 需要与第 9 节问题 4 一起明确。

### 第二轮对候选优先级的修正

1. 在 Candidate 1 前增加 contract containment：修复 automation comparator，扩展 audit，禁止 Budget 保存未知 classification，在 update 时重新校验 type eligibility，并修复 Agent batch 的原子性承诺。
2. Candidate 1 不应只是 literals catalog；它必须同时提供 identity、role、eligibility、normalization diagnostics 与 classification validation。
3. Candidate 2 必须覆盖 SQL predicate、Python matcher、Budget attribution、Automation predicate 与 untagged semantics，而不只 transaction analytics。
4. Candidate 3 迁移时要显式区分 historical ledger view tag 与 user label；不能把任意旧 ledger name backfill 成 Business classification。
5. Candidate 4 需要纳入 recurring principal/fee 与 income eligibility，避免只重构现有 Budget 公式。

### 未发现推翻项

- 三个 built-in expense-behavior roles 仍适合由产品代码集中拥有；第二轮没有发现需要把它们立即改为任意 database-configurable taxonomy 的证据。
- 也没有证据支持简单删除 free-form tags；它们有真实的组织/搜索用途，问题在于与 Business classification 共用字段和 query name。

## 11. 第三轮审视

状态：完成。

方法：第三轮不再继续搜索标签常量，而把 OpenAPI/generated client、HTTP schema、CLI、Agent、Goal、migration 与当前可用 PostgreSQL 当作多个独立 Adapter，检查它们是否投影自同一个领域 Interface。随后用真实存量反证代码中的 normalization/audit 声明。第三轮没有推翻 F-01 至 F-16；它进一步证明系统缺少的是可执行的 domain contract，而不是更多共享字符串。

### F-17：tag-scoped Goal 是不参与计算的幽灵契约

类型：第三轮新增发现

严重度：高

证据：

- `vestry/presentation/schemas/goals.py:172-235` 公开接受 `scope_type="tag"`，并只要求任意非空 `scope_value`；
- `vestry/ledger/models.py:1435-1490` 只约束 scope type 的字符串集合，不约束 tag taxonomy 或 scope shape；
- `vestry/ledger/repositories/goal.py:389-474` 原样持久化 scope，create/update 都不解析 Business classification；
- `vestry/application/services/goal_evaluator.py:41-155` 只从整份 Quant report 解析 `primary_metric` 与 `guardrails`，完全不读取 `scope_type`、`scope_ref_id` 或 `scope_value`；
- `vestry/application/services/goal_prompt.py:65-79` 只把 scope 格式化进 prompt 文本；
- `vestry/agents/ledger/tools.py:2873-2878` 又把 tag scope 作为 Agent 的公开能力；
- `GoalUpdateRequest` 没有 create request 的 shape validator。实测 `{"scope_type":"tag"}` 与 `{"scope_type":"ledger","scope_value":"Daily Expenses"}` 都能通过 update schema。

影响：调用方看到的是一个可执行的 scoped goal Interface，Implementation 实际执行的仍是 ledger-wide metric。两个相同 metric/target 的 goal，无论 scope 指向 Fixed、Daily 还是 Unexpected，都会得到相同 evaluation。update 还可以制造 create schema 本应拒绝的 scope shape。

建议：在 tag-aware Quant metric 真正存在前，从公开 enum 移除 tag scope，或显式标记为 descriptive-only。若保留，Goal Module 必须把 `scope` 编译成 Quant query predicate，并在 create、update、Agent 与 DB 共用同一 validator。不能让 prompt copy 承担执行语义。

### F-18：Business tag catalog 的 usage cohort 与 Budget cohort 不同

类型：第三轮新增发现，并加强 F-06/F-12

严重度：中高

证据：

- `vestry/ledger/repositories/transaction.py:60-86` 的 `list_business_tag_counts` 读取 ledger 的全部 transaction rows，没有限制 `type='expense'`；
- 每行虽通过 `extract_business_tag_from_stored` 收敛为三类，不会把任意 free-form label 暴露成 catalog option，但 income/transfer 上的 Business classification 仍会进入 count 与 `total_transactions_with_business_tag`；
- Budget、Quant 与 Onboarding 的 expense-behavior consumers 只按 expense 归集；
- 当前本地数据库中，recognized Business classification 分布为 expense 1,530、income 28、transfer 26。因此 endpoint 的 1,584 条统计中有 54 条不属于 Budget spend cohort。

影响：当前 UI 主要消费 options，count 偏差暂未直接改变预算金额；但 endpoint 名称与返回字段声称的是 Business tag transaction usage，而 Budgeting Adapter 又把它当 budget tag source。后续若用 count 排序、隐藏 unused tags 或显示 adoption rate，就会得到与财务计算不一致的结果。

建议：catalog definition 与 usage analytics 分离。Catalog Module 返回稳定 taxonomy；usage endpoint 必须显式接受/返回 cohort（例如 `expense_spend`），并与真正的 aggregation predicate 共用一个 selection Module。

### F-19：normalization 是 forward-only，latest schema 没有建立存量 invariant

类型：第三轮新增发现，并加强 F-04/F-10/F-13

严重度：高

证据：

- `alembic/versions/20260316_0003_consolidate_single_ledger.py:160-194` 直接把旧 ledger 语义写入 JSONB tags；
- `alembic/versions/20260428_0023_add_installment_tags.py:24-37` 与 `20260503_0025_add_subscription_tags.py:24-37` 只增加 unconstrained JSONB 数组；
- 后续 journal/source migrations 建立 `source_type/source_id`，但没有清理已存在的 operational tags 或 canonicalize Business aliases；
- `normalize_transaction_tags_for_write` 的引入只改变应用写路径；仓库中没有与之配套、可重复验证的 canonical backfill migration；
- 当前数据库已在 migration `20260804_0082`，仍有 1,068/1,694 条 expense 使用 short/Chinese/legacy alias，而不是唯一 canonical representation；非 demo cohort 仍有 27 条 transaction 带 legacy system marker。

影响：代码里的 normalizer 不能宣称 persistence invariant。每个 read/query Implementation 仍必须保留 Legacy Adapter，且没有完成条件；任何遗漏 legacy equivalence 的新 consumer 都会重现 F-01/F-02/F-04。typed provenance 与 string tag 的双轨也因此无法退休。

建议：把迁移做成版本化产品能力，而不是一次性脚本：先建立 classifier/audit、生成 dry-run report，再 canonical backfill，最后增加 typed constraint/index 和禁止 legacy write 的 gate。为 Legacy Adapter 明确存量阈值、cutover 与删除条件。

### F-20：strict audit 会对不满足真实 contract 的存量给出 PASS

类型：第三轮新增发现，并从 F-10 独立提升

严重度：高

2026-08-06 对当前本地数据库运行：

```text
python scripts/audit_transaction_tags.py --format summary --strict
Total transactions scanned : 1869
Audit-fail rows            : 0
Clean rows                 : 1869
AUDIT RESULT: PASS — all transactions satisfy the tag contract.
```

同一快照却同时存在：

- 1,068 条 expense 使用 legacy Business aliases；
- 164 条 expense 没有 recognized classification；
- 28 条 income 与 26 条 transfer 带 recognized Business classification；
- 32 条 transaction 带 `默认`、`subscription`、`credit-card-payment`、`auto_post` 或 cookie markers 等 system/provenance tag；
- subscription 对应的 69 条 typed-source transactions 中只有 8 条有 Business classification；installment 对应的 6 条中只有 3 条有分类。

原因：`scripts/audit_transaction_tags.py:56-79` 只把“出现两个以上不同 Business buckets”定义为失败。它不检查 canonical representation、type eligibility、required/unclassified policy、system marker、recurring templates、Budget/Goal scope，也不验证 typed provenance 与 tag provenance 的一致性。

影响：脚本名称与 PASS 文案提供了错误保证。它不能作为 migration gate、release gate 或“Legacy Adapter 可以删除”的证据。

建议：将 audit 输出拆成独立 invariant，并给每项 severity/owner：classification cardinality、canonical form、transaction-type eligibility、unclassified state、system marker、recurring template、scope resolvability、provenance consistency。`--strict` 应由显式 policy profile 决定，而不是把“没有多 bucket”命名为全部 contract。

### F-21：malformed HTTP tags 会被静默解释为“清空标签”

类型：第三轮新增发现

严重度：高

证据：

- `vestry/presentation/schemas/transactions.py:88,110-117` 声明 create `tags: list[str]`，但 before-validator 对任何非 list/tuple 值都返回 `[]`；
- `vestry/presentation/schemas/transactions.py:289,293-302` 对 update 使用同一转换；
- generated frontend 正确声明 `string[]`，但 raw HTTP caller、旧 client 或外部 integration 不一定遵守 generated type；
- 因此 `{"tags":"Daily Expenses"}`、`{"tags":{...}}` 不会得到 422：create 会变成 unclassified，update 会删除现有 tags。

影响：Interface 把输入 shape 错误和用户明确提交空数组合并成同一 command。这是 silent data loss，且会绕过上层对 Business classification required 的判断。

建议：Presentation Adapter 对非 array 立即 422；normalization Module 只接收已经完成 shape validation 的 `Sequence[str]`。清空必须是一个显式、可审计的有效操作。

### F-22：CLI transaction Adapter 已脱离共享 write Interface

类型：第三轮新增发现

严重度：高

证据：

- `vestry/cli/transactions.py:117-129,187-198` 的 create/update 始终传入 `category_name=`；
- `vestry/ledger/repositories/transaction.py:603-648` 只接受 `category_id`，没有 `category_name` 参数；
- 即使用户没有提供 `--category-name`，未知 keyword 仍会在 Python 调用边界抛出 `TypeError`；
- 所以 CLI 的 repeatable `--tag` 无法到达 normalization 或 persistence；当前也没有 transaction CLI 的 Interface-level conformance test。

影响：HTTP tests 锁定了一个 Adapter，但 CLI 已无声漂移。继续在每个 Adapter 复制 tag 参数、category 参数与规则，只会扩大 contract skew。

建议：HTTP、CLI、Agent 都适配到同一个 typed transaction command Module，并运行共享 conformance suite。CLI 不应直接绑定 repository 的易变 kwargs Interface。

### F-23：typed provenance 仍可由公开 caller 伪造展示语义

类型：第三轮新增发现，并深化 F-13

严重度：高

证据：

- `vestry/presentation/schemas/transactions.py:43-46,272` 在 create/update 暴露任意字符串 `entry_kind`；generated frontend 也只能得到 `string | null`；
- `vestry/application/services/transaction_write.py:51-87,970-990` 接受 `subscription_charge`、`installment_charge` 等 domain kind，但没有要求配套 `source_type/source_id`；缺失来源时回落为 `source_type="transaction"`；
- UI 又直接根据 `entry_kind` 选择 subscription/installment 展示语义；
- 未知或不兼容的 kind 不是显式失败，而会静默降级到 transaction-type default。

影响：从 string system tags 迁向 typed source fields 的方向是正确的，但当前 typed Interface 仍然是三个可分离的 representation。公开 caller 可以创建“看起来像 subscription、authoritative source 却是普通 transaction”的记录；UI、mutation guard 与审计会对同一 row 得出不同结论。

建议：普通 transaction create/update Interface 不应允许 caller 指定 domain-owned `entry_kind`。Subscription/Installment Adapter 应通过 discriminated typed command 原子地产生 `entry_kind/source_type/source_id`；read projection 同时返回 `managed_by` 或 `mutation_capabilities`，让 UI 不再从展示字符串猜 authority。

### F-24：User labels 在标准 UI 中可见但不可管理

类型：第三轮新增发现，并加强 Candidate 3/5

严重度：中高

证据：

- HTTP/generated contract 把 `tags` 声明为任意字符串数组；Agent、CLI、import/legacy data 都可能写入 free-form labels；
- `frontend/src/shared/businessTags.ts:94-109` 的 option catalog 只围绕三类 Business classification，edit helper 会保留未知 tags，但不把它们作为可管理控件；
- create/edit form 只提交一个 Business tag 值，不能新增或删除 `travel`、`work` 等 user labels；
- `frontend/src/components/transactions/TransactionCard.tsx:279-289` 又会显示全部 tags。

影响：用户能看到某个 label，却无法在主要 UI 中移除它。更根本地，UI 的单选 Business classification 与 API 的多值 user labels 不是同一个 Interface，却共用 `tags` 字段。

建议：拆成 `business_classification` 单选与 `user_labels` 多选/管理控件；Legacy Adapter 可以在 read/write 边界继续投影旧 JSONB，但 UI 不应再接触混合数组。

### 第三轮真实数据库快照

以下是 2026-08-06 对本地可用 PostgreSQL、migration `20260804_0082` 的只读审计。它证明“混合 representation 确实存在”，但本地数据包含 demo/开发数据，不能用来推断生产环境比例。

| 维度 | 快照 | 架构含义 |
|---|---:|---|
| Transactions | 1,869 | 1,800 行 tags 非空 |
| Expense classification | 1,530 / 1,694 | 164 行无 recognized classification |
| Expense legacy aliases | 1,068 / 1,694 | latest schema 不等于 canonical persistence |
| Income / transfer classification | 28 / 26 | eligibility policy 未统一 |
| System-marker rows | 32 | typed provenance 上线后 legacy channel 仍有存量 |
| Subscription sourced rows | 69 | 8 行有 Business classification，61 行未分类 |
| Installment sourced rows | 6 | 3 行有 Business classification，3 行未分类 |
| Demo marker | 900 | 885 同时有 ref，15 仅靠 tag 标记 |
| Tag-scoped budgets | 19 | 9 个 literals 映射到 3 个 semantic buckets；本快照未见 unknown scope |
| Goals | 4 | 全部 ledger-scoped；尚无本地 tag-scoped row |

存量中没有发现 multi-bucket row，也没有发现仅由 case/trim 造成的 near-alias。这不推翻 F-04/F-05：它只说明当前本地快照尚未触发那两种形态。相反，alias 数量与 audit PASS 的组合说明兼容读取仍在长期承担迁移债务。

### 第三轮架构收束

第三轮把 Candidate 1 至 5 收束为两个更深的 Module 和两个受控 Adapter：

1. `BusinessClassification` Module：拥有稳定 identity、eligibility、canonicalization diagnostics、scope compilation 与 aggregation predicate；它不拥有 user labels 或 provenance。
2. `LedgerTransactionContract` Module：以 typed command/read projection 暴露 classification、user labels、typed provenance 与 mutation capabilities；HTTP、CLI、Agent、UI 必须通过同一 conformance suite。
3. `LegacyTagAdapter`：只负责旧 JSONB representation 的双向投影与迁移审计；有明确 cutover 和删除条件，不再被称为主 contract。
4. `ProvenanceAdapter`：Subscription、Installment、Demo/Import 各自通过 typed command 建立 source identity；禁止普通 caller 拼装 domain-owned fields。

这组边界能同时提升 Depth、Leverage 与 Locality：新增分类或来源类型时，变化集中在一个领域 Module；各 Adapter 只投影能力，不再复制业务规则。关键 Seam 是 command validation、read projection、query compilation 与 legacy migration，而不是新的 constants 文件。

### 第三轮验证记录

- `pytest -q tests/test_goal_schemas.py tests/test_goal_evaluator.py tests/test_goal_evaluation_service.py tests/test_goal_repository.py tests/test_transaction_tag_contract.py`：65 项全部通过。现有测试通过并不否定 F-17/F-21；它说明测试没有覆盖 scope 对 evaluation 的实际影响，也没有覆盖 malformed HTTP tag shape。
- `python scripts/audit_transaction_tags.py --format summary --strict`：扫描 1,869 行，exit 0，并错误给出完整 contract PASS；该结果构成 F-20 的直接证据。
- 第三轮只读检查数据库与运行测试；没有修改实现、migration 或数据。

### 第三轮边界观察（不纳入 tag finding 编号）

- domain transaction type 仍识别 legacy `investment`，HTTP write enum 只有 expense/income/transfer，response 又退化为 `str`；这是相邻的 transaction classification contract drift，应在 `LedgerTransactionContract` 设计时一并处理。
- obligation item 的 `source_type` 是有限 union，summary projection 却是任意字符串；目前未发现 tag 计算错误，故不提升为本轮 tag finding。
- CSV 中 `classification` 同时命名 transaction semantic kind 与 recurring review decision；这是 glossary/Interface 命名债，暂未证明新的 tag 数据错误。

## 12. 审视记录

- 2026-08-06：完成第一轮，确认 F-01 至 F-06，提出 Candidate 1 至 5。
- 2026-08-06：启动第二轮 writer-to-consumer 审视。
- 2026-08-06：完成第二轮，新增 F-07 至 F-12；未推翻第一轮结论，调整实施顺序与测试清单。
- 2026-08-06：根据用户指出的双轨实现继续复核，确认 F-13，并由独立 writer-to-consumer 审视补充 F-14 至 F-16。
- 2026-08-06：运行 `pytest -q tests/test_transaction_tag_contract.py tests/test_recurring_journal_payloads.py`；52 项中 50 通过。2 个现存失败均因 subscription payload tests 未提供当前必需的 `occurrence_key`，表明 recurring contract tests 与实现签名已经漂移；本轮只写审视文档，未修改实现或测试。
- 2026-08-06：完成第三轮 public-contract 与 real-data 审视，新增 F-17 至 F-24；以最新本地 schema 的 1,869 条 transaction 快照确认 forward-only normalization 与 audit false assurance，并运行 65 项 targeted tests 全部通过。
