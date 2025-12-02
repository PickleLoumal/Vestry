# Vestry: Scout Agent (情报搜集者) 技术实施白皮书 v1.0

**文档级别**: 内部机密 (Confidential) **执行对象**: 后端工程团队, AI 架构师 **版本日期**: 2025-12-02

## 1. 战略定位与核心任务

在 Vestry 的 "LLM Family" 架构中，Scout 是系统的**感知层 (Perception Layer)**。 它的核心任务不是“回答问题”，而是**“构建上下文 (Context Building)”**。它负责从互联网、金融终端和非结构化文档中，为 Strategist（策略师）和 Quant（精算师）准备高质量、去噪的原始素材。

**工程北极星指标**:

1. **信噪比 (SNR)**: 极高。HENRYs 用户不需要海量新闻，只需要关键信号。
2. **溯源性 (Traceability)**: 每一条数据必须带有 `source_url`，严禁幻觉。
3. **时效性 (Freshness)**: 宏观数据需达到分钟级更新。

## 2. 核心架构设计 (Architecture)

Scout 系统采用 **“意图路由 + 多源融合” (Intent Routing + Multi-Source Fusion)** 架构。

### 2.1 模块拓扑

```
graph TD
    UserQuery[用户/系统指令] --> IntentParser[意图解析器 (LLM)]
    IntentParser -->|宏观/新闻| WebSearch[Web Search Engine]
    IntentParser -->|硬核数据| FinData[Financial Terminal]
    IntentParser -->|深度文档| DocParser[Document Processor]
    
    WebSearch -->|Raw HTML| Cleaner[去噪清洗]
    FinData -->|JSON| Normalizer[标准化]
    DocParser -->|PDF/Text| Chunker[RAG 切片]
    
    Cleaner --> Synthesis[情报合成 (LLM)]
    Normalizer --> Synthesis
    Chunker --> Synthesis
    
    Synthesis --> Output[Intelligence Payload]
```

### 2.2 关键组件选型 (Tech Stack)

| 组件            | 选型            |  理由                                                         |
| --------------- | ------------------- | ------------------------------------------------------------ |
| **Web Search**  | **Tavily API**      | Tavily 专为 AI Agent 优化，自动去噪，返回结构化内容，极大减少 Token 消耗。 |
| **Market Data** | **OpenBB SDK**      |  OpenBB 是开源界最全的金融数据聚合器，覆盖股票、加密、宏观经济 (FRED)。 |
| **Doc Parse**   | **Unstructured.io** |  能够精准解析财报中的复杂表格 (Table Parsing)，这是金融 RAG 的刚需。 |
| **Vector DB**   | **ChromaDB**        |  轻量级、本地优先，符合 Vestry 的“数据主权”理念。             |

## 3. 数据协议与接口规范 (Interface)

Scout 不输出自然语言段落，而是输出**结构化情报对象**。

### 3.1 输入指令 (Input Schema)

```
class ScoutTask(BaseModel):
    query: str          # e.g., "分析 Apple 最新的供应链风险"
    context: List[str]  # e.g., ["持有 AAPL", "关注消费电子"]
    depth: str          # "shallow" (新闻) | "deep" (10-K/研报)
```

### 3.2 输出载荷 (Output Payload)

```
{
  "source": "scout:hybrid",
  "timestamp": "2025-12-02T10:00:00Z",
  "summary": "Apple 供应链面临印度工厂良率挑战，但 Q4 预期依然稳健...",
  "signals": [
    {
      "type": "risk",
      "level": "medium",
      "description": "Geopolitical tension in manufacturing hubs",
      "citation": "[https://wsj.com/articles/](https://wsj.com/articles/)..."
    },
    {
      "type": "opportunity",
      "level": "high",
      "description": "Services revenue grew 15% YoY",
      "citation": "SEC 10-K Filing, Page 42"
    }
  ],
  "market_data": {
    "ticker": "AAPL",
    "pe_ratio": 28.5,
    "volatility_30d": 0.18
  }
}
```

## 4. 实施路线图 (Roadmap)

### Phase 1: “睁开眼睛” (MVP) - [当前冲刺]

**目标**: 能够回答“现在发生了什么”。

1. **集成 Tavily**: 实现通用互联网搜索。
2. **集成 yfinance**: 获取基础股价和汇率 (FX)。
3. **新闻摘要**: 对搜索结果进行简单的 LLM 总结。

### Phase 2: “专业洞察” (Alpha) - [Q3 2025]

**目标**: 能够回答“这意味著什么”。

1. **部署 OpenBB**: 接入宏观经济数据 (CPI, GDP, 利率)。
2. **持仓感知**: 自动根据用户 Firefly 账本中的资产列表，建立“关注清单”。
3. **事件驱动**: 当持仓股波动 >5% 时，自动触发 Scout 调查原因。

### Phase 3: “深度阅读” (Beta) - [Q4 2025]

**目标**: 能够回答“财报里藏了什么”。

1. **SEC EDGAR 管道**: 自动拉取 10-K/10-Q 文件。
2. **本地 RAG**: 搭建针对金融长文档的向量检索系统。
3. **表格还原**: 实现对财报中财务报表数据的精确提取。

## 5. 工程注意事项 (Engineering Notes)

1. **Cost Control (成本控制)**:
   - 外部搜索 API (Tavily) 和 LLM 推理都很昂贵。
   - **强制缓存**: 对于同一 Query，在 1 小时内直接返回缓存结果 (Redis)。
   - **模型分级**: 意图识别和简单清洗使用 `gpt-4o-mini`，只有最终摘要生成才使用 `gpt-4o`。
2. **Anti-Scraping (反爬策略)**:
   - 即使使用了 API，访问某些特定金融网站（如 SeekingAlpha）仍可能受阻。
   - 策略：**API First**。尽量不要自己写爬虫去抓网页，那是无底洞。依赖专业数据供应商。
3. **Compliance (合规)**:
   - Scout 获取的信息必须标记为“一般性市场资讯”，**严禁**标记为“投资建议”。
   - 所有数据源必须保留原始链接，以便 Guardian 进行核查。

**批准**: Vestry