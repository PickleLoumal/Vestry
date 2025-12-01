# Vestry 企业级技术架构实施详案

## —— 基于 "Firefly-Headless" 与 "Python-Brain" 的双核心金融系统

## 1. 执行摘要与架构总论 (Executive Summary & Architectural Vision)

### 1.1 战略背景：技术作为金融主权的基石

在 Project AIFO (AI Family Office) 的商业愿景中，我们面临着一个独特的市场断层：服务于 "亨利族" (HENRYs - High Earners, Not Rich Yet) 的个人财富管理系统。这一群体拥有复杂的资产结构（RSU、期权、加密资产），却被夹在功能匮乏的记账 App 与门槛高昂的私人银行之间 1。作为该项目的首席架构师，我们的任务并非仅仅开发一款软件，而是构建一套 **"数字主权金融基础设施" (Digital Sovereign Financial Infrastructure)**。

传统的金融科技架构通常采用单体应用（Monolithic）或简单的微服务架构，前端直接调用后端 API 进行 CRUD 操作。然而，这种模式无法支撑 Project AIFO 核心的 **"LLM Family" (大模型家族)** 理念。我们需要一个既能保证银行级账本准确性，又能承载 Agentic AI（代理智能）复杂推理能力的系统。因此，本实施详案提出并定义了 **"双核心" (Dual-Core)** 架构范式：

1. **确定性核心 (The Deterministic Core):** 基于 **"Firefly-Headless"** 的账本引擎。它是系统的“躯体”，负责绝对的数学准确性、ACID 事务一致性和双复式记账逻辑。
2. **概率性核心 (The Probabilistic Core):** 基于 **"Python-Brain"** 的认知引擎。它是系统的“大脑”，负责模糊推理、市场感知、策略生成以及多智能体（Multi-Agent）的编排。

### 1.2 核心设计哲学

在深入代码实现之前，必须确立贯穿整个工程实施的三大原则：

- **本地优先与零信任 (Local-First & Zero-Trust):** 鉴于目标用户对隐私的极致敏感 1，架构设计默认数据存储于用户本地或私有云容器中。任何流向公有云大模型（如 GPT-4）的数据必须经过脱敏（Redaction）处理。系统假设外部 API 均不可信，所有 AI 生成的建议必须经过内部“审计师”智能体的校验。
- **代码即建议 (Code as Advice):** 为了规避 RIA (注册投资顾问) 的监管风险，我们的系统不直接输出“买入/卖出”指令，而是输出“可执行的代码与模拟结果”。"Quant" 智能体生成的不是文本建议，而是 Python 模拟脚本，由用户决定是否采信其运行结果。
- **静奢美学的工程映射 (Engineering "Quiet Luxury"):** 前端的“静奢”风格 映射到后端工程上，意味着极低的延迟（Low Latency）和极高的稳定性。UI 的极简主义要求后端处理极其复杂的数据清洗工作，只向前端输送经过高度提炼的“信号”，而非原始数据的“噪音”。

## 2. 核心系统 I：Firefly-Headless 账本引擎实施 (The Deterministic Core)

Firefly III 是目前开源界最成熟的个人财务管理系统，支持严格的双复式记账标准。然而，原生的 Firefly III 包含繁重的 Blade 模版前端，且设计初衷为手动记账，不符合 AIFO 自动化、无头化（Headless）的需求。因此，我们需要对其进行深度改造。

### 2.1 架构改造：从 Monolith 到 Headless API

我们将剥离 Firefly III 的 Web 界面层，仅保留其作为 **RESTful JSON API Server** 的功能。

#### 2.1.1 容器化部署策略

在 `docker-compose.yml` 中，我们定义经过修剪的 Firefly 服务。为了提高吞吐量，我们替换默认的 Apache 为 **Nginx + PHP-FPM** 的组合，并针对 API 调用进行调优。

YAML

```
version: '3.9'
services:
  # 核心账本服务：Firefly-Headless
  ledger_core:
    image: fireflyiii/core:latest
    container_name: aifo-ledger-core
    restart: always
    volumes:
      - firefly_upload:/var/www/html/storage/upload
      # 挂载自定义配置文件以覆盖默认行为
      -./config/firefly-headless.env:/var/www/html/.env
    networks:
      - internal_brain_net # 仅允许内部网络访问，隔绝公网
    environment:
      - APP_ENV=production
      - APP_DEBUG=false
      - SITE_OWNER=mail@example.com
      - TRUSTED_PROXIES=**
      # 禁用不必要的中间件以提升性能
      - DISABLE_FRAME_HEADERS=true
    depends_on:
      - ledger_db

  # 专用数据库
  ledger_db:
    image: mariadb:10.10
    container_name: aifo-ledger-db
    command: --transaction-isolation=READ-COMMITTED --binlog-format=ROW
    volumes:
      - ledger_db_data:/var/lib/mysql
    networks:
      - internal_brain_net
    environment:
      - MYSQL_RANDOM_ROOT_PASSWORD=yes
      - MYSQL_USER=firefly
      - MYSQL_PASSWORD_FILE=/run/secrets/db_password
      - MYSQL_DATABASE=firefly
```

**工程考量：**

- **网络隔离 (Network Isolation):** `ledger_core` 服务仅连接到 `internal_brain_net`，这意味着用户无法直接通过浏览器访问 Firefly 原生界面，必须通过 AIFO 的前端应用（经由 Python-Brain 中转或直接调用 API）访问。这强制了 UI/UX 的统一性。
- **事务隔离级别:** 将 MariaDB 设置为 `READ-COMMITTED`，对于高并发的自动记账场景（如批量导入一年的银行流水）至关重要，能有效减少死锁。

### 2.2 数据模型扩展 (Schema Extension)

原生的 Firefly 数据表结构（如 `transactions`, `accounts`）无法满足 Agentic AI 的上下文需求。我们需要利用 Firefly 的 `user_flags` 或 `piggy_banks` (逻辑借用) 表，或者通过外挂元数据表的方式进行扩展。我们选择 **"Shadow Table" (影子表)** 策略，在不破坏 Firefly 核心升级能力的前提下注入 AI 所需数据。

**表结构设计：`ai_transaction_context`**

| **字段名**             | **类型**       | **描述**                                                  | **数据来源**   |
| ---------------------- | -------------- | --------------------------------------------------------- | -------------- |
| `transaction_id`       | `BIGINT (FK)`  | 关联 Firefly 原生交易 ID                                  | Firefly Core   |
| `scout_classification` | `VARCHAR(64)`  | Scout 智能体判定的消费类别（如 "Impulse Buy" - 冲动消费） | Scout Agent    |
| `quant_risk_score`     | `DECIMAL(3,2)` | 该笔交易对现金流风险的影响评分 (0.00-1.00)                | Quant Agent    |
| `embedding_uuid`       | `CHAR(36)`     | 关联向量数据库中的语义向量 ID                             | Vector DB      |
| `audit_status`         | `ENUM`         | `unverified`, `verified`, `flagged`                       | Guardian Agent |
| `original_source_raw`  | `JSON`         | 银行原始报文（Plaid JSON Payload），用于审计回溯          | Importer       |

此表存储在 `ledger_db` 中，但由 Python-Brain 进行维护。通过 `JOIN` 查询，AI 可以获得“这笔 $500 的支出是必须的吗？”这样的语义信息，而不仅仅是“支出 $500”的数字信息。

### 2.3 银行同步管道：Plaid/MX 的 ETL 实现

为了解决 HENRYs 资产分散的问题，我们需要构建一个高可用的 ETL (Extract, Transform, Load) 管道。

组件：aifo-importer-service (Golang)

选择 Golang 是因为其在处理并发 I/O (Webhook 接收) 时的卓越性能。

1. **Extract (提取):** 监听 Plaid Webhook (`DEFAULT_UPDATE`)。一旦触发，调用 `/transactions/sync` 获取增量数据。
2. **Transform (转换):**
   - **清洗:** 去除交易描述中的乱码和无关字符 (如 "Uber *Trip 283748").
   - **归一化:** 将 Plaid 的 Category ID 映射到 Firefly 的 Tag 系统。
   - **去重:** 使用 `SHA256(amount + date + merchant_name)` 生成指纹，与数据库比对。
3. **Load (加载):** 调用 Firefly API `POST /api/v1/transactions` 写入数据。

**关键代码逻辑 (Go 伪代码):**

Go

```
func (s *ImporterService) ProcessWebhook(payload PlaidWebhook) {
    // 1. 获取最新交易
    transactions := plaidClient.GetTransactions(payload.AccessToken, payload.NewTransactions)
    
    for _, tx := range transactions {
        // 2. 生成确定性指纹
        fingerprint := GenerateHash(tx)
        
        // 3. 检查幂等性
        if s.Redis.Exists(fingerprint) {
            continue // 跳过重复
        }
        
        // 4. 转换为 Firefly 格式
        fireflyTx := ConvertToFirefly(tx)
        
        // 5. 写入账本
        resp, err := s.FireflyClient.CreateTransaction(fireflyTx)
        if err == nil {
            // 6. 触发 AI 分析事件 (通过 Redis Pub/Sub)
            s.EventBus.Publish("new_transaction", resp.ID)
        }
    }
}
```

这一步不仅是数据录入，更是 **"Cognitive Trigger" (认知触发器)**。一旦数据落库，立即通过消息队列唤醒 "Scout" 智能体，开始分析。

## 3. 核心系统 II：Python-Brain 认知引擎实施 (The Probabilistic Core)

Python-Brain 是 AIFO 的核心智能中枢。它不是简单的脚本集合，而是基于 **FastAPI** 的微服务集群，负责编排 "LLM Family"。

### 3.1 技术栈选型

- **Web 框架:** **FastAPI**。利用其原生的 `async/await` 支持，完美适配 AI 推理这种 I/O 密集型任务（等待 GPU 响应）。同时，Pydantic 提供了严格的数据验证，这在金融系统中不可或缺。
- **任务队列:** **Celery** + **Redis**。AI 推理（尤其是 CoT 链式推理）耗时较长，不能阻塞 HTTP 请求。所有分析任务均异步执行。
- **向量数据库:** **ChromaDB**。嵌入式、轻量级、无需单独运维服务器，符合 "Local-First" 策略。
- **Agent 框架:** **MetaGPT**。AIFO 选择了 MetaGPT 而非 AutoGen，是因为 MetaGPT 的 SOP (Standard Operating Procedure) 理念更符合家族办公室严谨的业务流程 1。我们需要的是按照严格步骤（搜集->审计->计算->决策）执行的专家团队，而不是一群闲聊的机器人。

### 3.2 向量记忆系统：构建金融语境 (Semantic Context)

为了让 "Strategist" (策略师) 理解用户的长期财务状况，我们需要构建一个混合检索系统。

ChromaDB 集合设计：financial_memory

每个文档块 (Chunk) 包含以下元数据：

JSON

```
{
  "content": "用户担心 2025 年科技股崩盘，希望保留 20% 现金仓位。",
  "metadata": {
    "timestamp": "2024-11-30",
    "source_type": "user_journal", // 来源：用户日志、财报、新闻
    "sentiment": "anxious",         // 情感色彩：焦虑
    "related_assets":,
    "verified_by_guardian": true
  }
}
```

检索策略 (Hybrid Search):

当用户提问 "我现在能买房吗？" 时，系统执行两步检索：

1. **语义检索 (Dense Retrieval):** 在 ChromaDB 中寻找与 "买房"、"大额支出" 相关的历史对话和文档。

2. 结构化检索 (Sparse Retrieval): 在 Firefly 数据库中查询当前的净资产 (Net Worth) 和现金流 (Cash Flow)。

   这种结合了非结构化记忆与结构化账本的方法，即 RAG (Retrieval-Augmented Generation) 在金融领域的特化应用。

## 4. "LLM Family" 智能体家族详细实施方案

AIFO 的核心竞争力在于四个异构专家的协作。我们将详细拆解每个智能体的代码实现逻辑。

### 4.1 成员 1：搜集者 (The Scout) — 外部情报官

职责: 连接互联网与金融终端，获取未经加工的原始数据。

技术实现: 集成 OpenBB SDK 与 Tavily Search API。

代码逻辑范式 (Python):

Scout 不仅仅是搜索，它需要进行 "Context-Aware Scraping" (上下文感知抓取)。

Python

```
class ScoutAgent:
    def __init__(self, user_portfolio):
        self.portfolio = user_portfolio # 用户持仓列表
        self.openbb = OpenBBClient()
        self.tavily = TavilyClient()

    async def gather_intelligence(self):
        # 1. 针对性宏观扫描
        # 如果用户持有大量科技股，Scout 会特意关注纳斯达克波动
        sectors = self._extract_sectors(self.portfolio)
        macro_news = await self.tavily.search(f"Market outlook for {sectors} 2025")

        # 2. 深度数据获取 (Hard Data)
        # 调用 OpenBB 获取确切的财务比率
        fundamental_data = {}
        for ticker in self.portfolio.top_holdings:
            # 获取 PE, PB, Free Cash Flow
            metrics = self.openbb.stocks.fa.metrics(ticker)
            fundamental_data[ticker] = metrics

        # 3. 信号过滤
        # 使用轻量级模型 (gpt-4o-mini) 过滤掉低相关性新闻
        filtered_news = self._filter_noise(macro_news)
        
        return IntelligenceReport(news=filtered_news, data=fundamental_data)
```

**深度洞察:** Scout 的设计核心在于**去噪**。HENRYs 每天面对海量信息，Scout 的价值在于“如果不重要，就不要告诉我”。通过将用户持仓作为过滤器的权重，系统实现了个性化的情报流。

### 4.2 成员 2：审计师 (The Guardian) — 真相守卫者

职责: 事实核查、反幻觉、合规审查。

技术实现: DeepEval 框架 + Self-Reflection 模式。

在金融领域，幻觉是致命的。Guardian 采用 **"Adversarial Verification" (对抗性验证)** 机制 1。

**验证流程 (SOP):**

1. **输入拦截:** 拦截其他智能体生成的任何包含数字或断言的输出。

2. **源头追溯:** 提取断言中的数据点（例如 "特斯拉上季度营收 250 亿美元"）。

3. **交叉验证:** 独立调用权威数据源（如 SEC Edgar API 或 Firefly 内部账本）进行比对。

   - `if abs(claim_value - true_value) > threshold: raise Alert`

4. DeepEval 单元测试:

   在 Prompt 中嵌入测试用例。

   - *Metric:* `HallucinationMetric`
   - *Metric:* `G-Eval` (用于评估合规性语气)

Prompt 模板示例:

Role: You are a strict Financial Auditor.

Task: Verify the following claim made by the Strategist Agent.

Claim: "Based on your spending, you can afford a $5,000 vacation."

Evidence: Firefly Ledger indicates User Cash Balance = $4,200.

Instruction: The claim is MATHEMATICALLY FALSE. Reject the output and return a correction based strictly on the Evidence. Do not be polite. Be accurate.

### 4.3 成员 3：精算师 (The Quant) — 理性计算引擎

职责: 执行复杂的数学模拟，生成代码而非文本。

技术实现: PandasAI + E2B Sandbox (安全沙箱) 1。

这是 LLM 与传统计算结合的完美案例。LLM 不擅长计算（容易出错），但擅长写代码。

沙箱执行机制:

为了安全，用户不能直接在宿主机运行 AI 生成的代码。我们使用 E2B 提供的临时沙箱环境。

1. **代码生成:** Quant 接收任务 "模拟未来 10 年 4% 通胀下的资产净值"。它生成一段使用 `numpy` 和 `matplotlib` 的 Python 脚本。
2. **沙箱隔离:** 系统启动一个隔离的 Docker 容器（限制网络访问，仅允许输出 stdout/stderr）。
3. **执行与捕获:** 脚本在容器内运行，生成 JSON 数据或 PNG 图片的 Base64 编码。
4. **结果回传:** 容器销毁，结果返回给主程序。

数据透视表生成:

Quant 还可以利用 PandasAI 直接对 Firefly 导出的 CSV 进行 SQL 风格的查询，例如 "Show me my monthly spending on 'Coffee' vs 'Gym' for the last 24 months grouped by quarter."

### 4.4 成员 4：策略师 (The Strategist) — 首席财务官

职责: 综合决策、情感共鸣、最终输出。

技术实现: GPT-4o + Prompt Chaining (提示链)。

Strategist 是整个系统的“门面”。它不仅要懂财务，还要懂“人”。

**Persona 注入 (System Prompt):**

> "你不是一个客服机器人。你是一位服务于超高净值家族的首席财务官 (CFO)。你的名字是 AIFO。你的语气冷静、专业、略带保守（Quiet Luxury）。你从不使用感叹号。你从不推销产品。你的建议总是基于数据（引用 Scout），经过验证（引用 Guardian），并包含数学模型（引用 Quant）。在给出建议前，先确认用户的风险偏好。"

冲突解决逻辑:

当 Quant 的理性计算（建议卖出心爱的跑车）与用户的情感偏好（喜欢跑车）冲突时，Strategist 执行 "Trade-off Analysis" (权衡分析)：

- "虽然从纯财务角度（Quant数据）保留跑车不仅不产生收益且维护成本高昂，但考虑到其为您带来的非财务效用，建议我们在其他非必要支出（如餐饮）上削减 15% 以平衡预算。"

## 5. 编排与工作流：MetaGPT SOP 实施

我们将上述智能体编排进具体的业务场景中。最核心的场景是 **"Monday Morning Memo" (周一晨报)** 1。

### 5.1 晨报生成管道 (Pipeline)

这是一个定时触发的自动化任务 (`cron: 0 8 * * MON`)。

**阶段 1：数据聚合 (Aggregation)**

- Firefly 导出上周 `IncomeStatement` 和 `BalanceSheet`。
- Scout 抓取上周 `PortfolioNews`。

**阶段 2：并行处理 (Parallel Processing)**

- **Quant 任务:** 计算本周 "Burn Rate" (燃烧率) 和 "Runway" (生存期)。如果市场下跌 10%，资产缩水多少？(Stress Test)。
- **Guardian 任务:** 预审 Scout 的新闻，剔除假新闻。

**阶段 3：合成 (Synthesis)**

- Strategist 接收所有 JSON 数据。
- 应用 **"Chain of Thought" (思维链)**：
  1. *Review:* 回顾本周财务变动。
  2. *Analyze:* 分析外部市场对内部资产的影响。
  3. *Predict:* 预测下周可能的风险点。
  4. *Advise:* 给出 3 条具体建议。

**阶段 4：交付 (Delivery)**

- 生成一份 Markdown 格式的报告。
- 通过 Frontend 推送通知。

**数据结构展示：周报 JSON Payload**

JSON

```
{
  "report_id": "2025-W48",
  "summary": "本周净资产增长 1.2%，主要由 NVDA 财报驱动。支出控制在预算内。",
  "sections":
}
```

## 6. 前端架构：静奢美学的代码实现

前端不仅仅是 UI，它是用户与 AIFO 交互的触点。我们采用 **React Native** (移动端) 和 **Electron** (桌面端) 共享 codebase 的策略。

### 6.1 设计语言系统 (Design System): Neobrutalism & Quiet Luxury

为了实现 中描述的“新粗野主义”与“静奢”风格，我们需要定制 UI 组件库。

**色彩变量 (Tailwind CSS Config):**

JavaScript

```
module.exports = {
  theme: {
    colors: {
      'void': '#0A0A0A',      // 深邃黑背景
      'concrete': '#1F1F1F',  // 粗野主义结构块
      'electric-blue': '#0047FF', // 高饱和度强调色 (数据点)
      'text-primary': '#E0E0E0',
      'text-muted': '#6B6B6B',
    },
    fontFamily: {
      'mono':, // 数据展示：代码感
      'serif':,  // 叙述文本：杂志感
    }
  }
}
```

**交互模式：反多巴胺 (Anti-Dopamine UX)**

- **无无限滚动 (No Infinite Scroll):** 内容展示完毕即止，给用户“完成感”。
- **延迟渲染 (Deliberate Latency):** 在展示深度推理结果时，不使用旋转的 Spinner，而是逐行打字显示后台 Agent 的工作日志（"Scout 正在阅读财报..."）。这种“透明化”增加了信任感，将等待时间转化为价值感知。

### 6.2 状态管理与离线优先

使用 **TanStack Query** 处理服务端状态，结合 **WatermelonDB** 进行本地持久化。

- **离线模式:** 即使断网，用户也可以查看缓存的账本和周报。
- **乐观更新 (Optimistic UI):** 用户修改分类时，界面立即更新，后台异步同步给 Firefly。

## 7. 基础设施与 DevOps：企业级部署方案

### 7.1 部署架构选择

鉴于 Project AIFO 支持私有化部署，我们提供两套方案：

1. **Sovereign Edition (个人主权版):** 基于 Docker Compose，一键运行在用户的 NAS 或本地服务器上。
2. **Enterprise Cloud (托管云版):** 基于 Kubernetes (K8s)，每个用户拥有独立的 Namespace 和 PVC (Persistent Volume Claim)，确保数据物理隔离。

### 7.2 监控与可观测性 (Observability)

对于这样一个复杂的 Agent 系统，调试是噩梦。我们需要构建完整的监控栈。

- **LangFuse / Arize Phoenix:** 专门用于监控 LLM 应用。记录每一次 Agent 交互的 Token 消耗、延迟、Prompt 和 Response。
- **Prometheus + Grafana:** 监控 Firefly 数据库性能、API 吞吐量、Redis 队列长度。
- **关键指标:**
  - `hallucination_rate`: Guardian 驳回建议的频率。
  - `financial_accuracy`: 账本对账的误差率（应为 0）。

## 8. 安全与合规工程 (Security & Compliance Engineering)

### 8.1 零知识加密 (Zero-Knowledge Encryption)

在 "Enterprise Cloud" 模式下，我们必须保证 AIFO 员工无法查看用户数据。

- **客户端加密:** 数据在上传前，使用用户的主密码（Master Password）派生的密钥进行 AES-256-GCM 加密。
- **同态加密 (Homomorphic Encryption) 探索:** 虽然目前技术尚不成熟，但在未来路线图中，我们将探索允许 LLM 在不解密数据的情况下进行推理的技术。目前阶段，依靠 **TEE (Trusted Execution Environments)** 如 AWS Nitro Enclaves 来处理敏感的推理任务。

### 8.2 PII 脱敏管道 (PII Redaction Pipeline)

在将 Prompt 发送给 OpenAI 之前，必须经过 **Microsoft Presidio** 过滤器。

- **识别:** 自动识别姓名、SSN、信用卡号、具体地址。

- **替换:** 替换为 `<PERSON_1>`, `<ID_CARD>`, `<LOC_HOME>`。

- 还原: LLM 返回结果后，系统再将占位符还原为真实信息。

  这确保了即使用户在日记中写了敏感信息，OpenAI 得到的也只是脱敏后的文本。

### 8.3 监管合规 (SEC/RIA)

根据 和 1，为了避免被认定为投资顾问：

- **免责声明注入:** 每一个 Strategist 的输出末尾都会强制追加 Hash 校验的免责声明。
- **非自由裁量权 (Non-Discretionary):** 系统永远没有权限“自动执行”交易。它只能生成建议，用户必须手动点击“执行”或“记录”。这个“Human-in-the-loop”步骤是合规的关键。

## 9. 结论与未来展望

Project AIFO 的技术架构是对现有 Fintech 模式的一次颠覆。通过将严谨的 **Firefly-Headless** 账本与灵活的 **Python-Brain** 认知引擎结合，并利用 **"LLM Family"** 的多智能体协作，我们成功构建了一个既具备银行级安全性，又拥有家族办公室级智慧的系统。

这套架构不仅仅解决了 HENRYs 的痛点，它实际上定义了 AI 时代个人金融软件的新标准：**不仅是记录者，更是思考者；不仅是工具，更是伙伴。** 随着实施的推进，AIFO 将成为用户在动荡经济周期中坚实的数字锚点。

